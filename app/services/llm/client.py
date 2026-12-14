"""
LLM Client wrapper for NVIDIA NIM and Groq with timeout, retry, and error handling.

Provides a unified interface for LLM calls with structured output support.
"""
import asyncio
import logging
import re
from typing import Any, Optional, Type, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.output_parsers import PydanticOutputParser
from pydantic import BaseModel

from app.core.config import get_settings
from app.observability.llm_metrics import track_llm_call
from app.tools.booking_tools import TOOLS

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Max wait time for auto-retry on rate limit (seconds)
MAX_AUTO_RETRY_WAIT = 60
# When a fallback provider is configured, cap the primary 429 wait.
MAX_PRIMARY_WAIT_WITH_FALLBACK = 20

# 4xx status codes that should trigger fallback (bad key / retired model) in addition to 429.
FALLBACK_4XX_STATUS_CODES = {401, 403, 404, 410}
_logged_primary_unavailable_statuses: set[int] = set()

# Pattern to extract retry-after from Groq error message
# e.g., "Please try again in 6m16.272s" or "Please try again in 30s"
RETRY_AFTER_PATTERN = re.compile(r"try again in\s+(?:(\d+)m)?(\d*\.?\d*)s?")

# Pattern for NVIDIA rate limit messages
NVIDIA_RETRY_AFTER_PATTERN = re.compile(r"retry[-\s]?after[:\s]+(\d+)")


def parse_retry_after(error_message: str) -> Optional[float]:
    """Parse retry-after seconds from error message.

    Args:
        error_message: The error message string from API

    Returns:
        Wait time in seconds, or None if not parseable
    """
    # Try Groq format first
    match = RETRY_AFTER_PATTERN.search(error_message)
    if match:
        minutes = int(match.group(1)) if match.group(1) else 0
        seconds = float(match.group(2)) if match.group(2) else 0
        return minutes * 60 + seconds

    # Try NVIDIA format
    match = NVIDIA_RETRY_AFTER_PATTERN.search(error_message.lower())
    if match:
        return float(match.group(1))

    return None


# NVIDIA's documented request flag to turn reasoning off for Nemotron models.
NEMOTRON_THINKING_OFF = {"chat_template_kwargs": {"enable_thinking": False}}

_THINK_TAG_RE = re.compile(r"<(think|reasoning)>", re.IGNORECASE)
_REASONING_KWARGS = ("reasoning_content", "reasoning")


def nemotron_extra_body(model: str) -> Optional[dict]:
    """The extra request body for a model: thinking off for Nemotron, else None."""
    if "nemotron" in (model or "").lower():
        return {"chat_template_kwargs": dict(NEMOTRON_THINKING_OFF["chat_template_kwargs"])}
    return None


def llm_usage_counts(response: Any, provider: str) -> dict:
    """Counts and flags for one model response; never any content.

    - completion_tokens / reasoning_tokens: from usage_metadata (reasoning only
      if the provider reports completion_tokens_details.reasoning_tokens).
    - reasoning_field: "yes" if a reasoning field reached the message
      (additional_kwargs or reasoning content blocks); "no" when it would be
      visible but is absent; "not_exposed" for the NVIDIA client, because
      langchain_openai's ChatOpenAI drops non-standard fields such as
      reasoning_content, so their absence proves nothing.
    - think_tags: inline <think>/<reasoning> tags in the text (checked before
      they are stripped).
    """
    usage = getattr(response, "usage_metadata", None) or {}
    details = usage.get("output_token_details") or {}
    reasoning_tokens = details.get("reasoning")
    extra = getattr(response, "additional_kwargs", None) or {}
    content = getattr(response, "content", None)
    has_field = any(extra.get(k) for k in _REASONING_KWARGS) or (
        isinstance(content, list)
        and any(
            isinstance(b, dict) and b.get("type") in ("reasoning", "thinking", "reasoning_content")
            for b in content
        )
    )
    if has_field:
        reasoning_field = "yes"
    else:
        reasoning_field = "not_exposed" if provider == "nvidia" else "no"
    think_tags = isinstance(content, str) and bool(_THINK_TAG_RE.search(content))
    return {
        "completion_tokens": usage.get("output_tokens"),
        "reasoning_tokens": reasoning_tokens,
        "reasoning_field": reasoning_field,
        "think_tags": think_tags,
    }


def strip_thinking_tags(content: str) -> str:
    """Strip <think>...</think> or <reasoning>...</reasoning> tags from model output."""
    # Remove <think>...</think> tags
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE)
    # Remove <reasoning>...</reasoning> tags
    content = re.sub(r"<reasoning>.*?</reasoning>", "", content, flags=re.DOTALL | re.IGNORECASE)
    # Clean up extra whitespace
    content = re.sub(r"\n\s*\n\s*\n", "\n\n", content)
    return content.strip()


class LLMClient:
    """
    Wrapper around chat models (NVIDIA NIM / Groq) with timeout, retry, and structured output support.

    Features:
    - Configurable timeout
    - Exponential backoff retry
    - Structured output via Pydantic models
    - Token usage logging
    - Metrics tracking (latency, tokens, success/fallback rates)
    - Strips thinking/reasoning tags from replies
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        timeout: Optional[int] = None,
        provider: Optional[str] = None,
        base_url: Optional[str] = None,
    ):
        settings = get_settings()
        self.provider = provider or settings.llm_provider

        if self.provider == "nvidia":
            self.api_key = api_key or settings.nvidia_api_key
            self.model = model or settings.nvidia_model
            self.temperature = temperature if temperature is not None else settings.nvidia_temperature
            self.max_tokens = max_tokens or settings.nvidia_max_tokens
            self.timeout = timeout or settings.nvidia_timeout
            self.base_url = base_url or settings.nvidia_base_url
        else:  # groq
            self.api_key = api_key or settings.groq_api_key
            self.model = model or settings.groq_model
            self.temperature = temperature if temperature is not None else settings.groq_temperature
            self.max_tokens = max_tokens or settings.groq_max_tokens
            self.timeout = timeout or settings.groq_timeout
            self.base_url = None

        if not self.api_key:
            provider_key = "NVIDIA_API_KEY" if self.provider == "nvidia" else "GROQ_API_KEY"
            raise ValueError(f"{provider_key} is required but not set")

        self._client: Optional[BaseChatModel] = None
        self._fallback_client: Optional["LLMClient"] = None
        self._fallback_enabled = False
        # Only the primary (non-fallback) client configures a provider fallback.
        if provider is None:
            fallback_provider = settings.resolved_llm_fallback_provider()
            if fallback_provider == "groq" and self.provider != "groq" and settings.groq_api_key:
                self._fallback_enabled = True

    def _create_client(self) -> BaseChatModel:
        """Create the appropriate chat model based on provider."""
        if self.provider == "nvidia":
            # Use ChatOpenAI with NVIDIA's OpenAI-compatible endpoint
            from langchain_openai import ChatOpenAI
            # Nemotron: thinking off, via the explicit extra_body parameter
            extra_body = nemotron_extra_body(self.model)
            kwargs = {
                "api_key": self.api_key,
                "model": self.model,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                "timeout": self.timeout,
                "base_url": self.base_url,
            }
            if extra_body:
                kwargs["extra_body"] = extra_body
            return ChatOpenAI(**kwargs)
        else:  # groq
            from langchain_groq import ChatGroq
            return ChatGroq(
                api_key=self.api_key,
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                timeout=self.timeout,
            )

    @property
    def client(self) -> BaseChatModel:
        """Lazy initialization of chat model client."""
        if self._client is None:
            self._client = self._create_client()
        return self._client

    @property
    def client_with_tools(self) -> BaseChatModel:
        """Get chat model with booking tools bound."""
        client = self.client
        return client.bind_tools(TOOLS)

    async def ainvoke_with_tools(
        self,
        messages: list[BaseMessage],
        operation: str = "chat_with_tools",
    ) -> Any:
        """
        Invoke the LLM with tools bound, using the retry/error handling logic.

        Args:
            messages: List of messages to send to the LLM
            operation: Name of the operation for metrics tracking

        Returns:
            Raw AIMessage response (with tool_calls if any)

        Raises:
            Exception: If LLM call fails after retries (including rate limits with long retry_after)
        """
        client_with_tools = self.client_with_tools

        async def _call() -> Any:
            response = await client_with_tools.ainvoke(messages)
            # Counts only, never content (checked before think tags are stripped)
            counts = llm_usage_counts(response, self.provider)
            logger.info(
                "LLM usage: provider=%s model=%s operation=%s completion_tokens=%s "
                "reasoning_tokens=%s reasoning_field=%s think_tags=%s",
                self.provider,
                self.model,
                operation,
                counts["completion_tokens"],
                "n/a" if counts["reasoning_tokens"] is None else counts["reasoning_tokens"],
                counts["reasoning_field"],
                counts["think_tags"],
            )
            # Strip thinking tags from content if present
            if hasattr(response, "content") and isinstance(response.content, str):
                response.content = strip_thinking_tags(response.content)
            return response

        # Track metrics
        async with track_llm_call(self.model, operation) as tracker:
            try:
                result = await _call()
                tracker.set_success(True)
                logger.debug("LLM provider answered: provider=%s model=%s operation=%s", self.provider, self.model, operation)
                logger.info("LLM call successful: model=%s, operation=%s, response_type=%s", self.model, operation, type(result).__name__)
                return result
            except Exception as e:
                error_msg = str(e)
                is_rate_limit = self._is_rate_limit_error(error_msg)

                if is_rate_limit:
                    retry_after = parse_retry_after(error_msg)
                    logger.warning(
                        "LLM rate limit hit: provider=%s, model=%s, operation=%s, retry_after=%ss",
                        self.provider,
                        self.model,
                        operation,
                        retry_after,
                    )

                    max_wait = MAX_PRIMARY_WAIT_WITH_FALLBACK if self._fallback_enabled else MAX_AUTO_RETRY_WAIT
                    if retry_after is not None and retry_after <= max_wait:
                        logger.info("Waiting %ss before retry (auto-retry)", retry_after)
                        await asyncio.sleep(retry_after)
                        try:
                            result = await _call()
                            tracker.set_success(True)
                            logger.debug("LLM provider answered: provider=%s model=%s operation=%s (after retry)", self.provider, self.model, operation)
                            logger.info("LLM call successful after rate limit retry: provider=%s, model=%s, operation=%s", self.provider, self.model, operation)
                            return result
                        except Exception as retry_e:
                            if self._should_fallback(retry_e):
                                self._log_primary_unavailable(retry_e)
                                fallback = self._get_fallback_client()
                                if fallback is not None:
                                    self._log_fallback(retry_e)
                                    try:
                                        result = await fallback.ainvoke_with_tools(messages, operation=operation)
                                        tracker.set_fallback(True)
                                        tracker.set_success(True)
                                        return result
                                    except Exception:
                                        tracker.set_success(False, error_type=type(retry_e).__name__)
                                        raise
                            tracker.set_success(False, error_type=type(retry_e).__name__)
                            logger.error("LLM call failed after rate limit retry: provider=%s, model=%s, operation=%s, error=%s", self.provider, self.model, operation, type(retry_e).__name__)
                            raise
                    else:
                        # If a fallback exists, prefer it over a long wait (or unknown retry-after).
                        if self._should_fallback(e):
                            self._log_primary_unavailable(e)
                            fallback = self._get_fallback_client()
                            if fallback is not None:
                                self._log_fallback(e)
                                try:
                                    result = await fallback.ainvoke_with_tools(messages, operation=operation)
                                    tracker.set_fallback(True)
                                    tracker.set_success(True)
                                    return result
                                except Exception:
                                    tracker.set_success(False, error_type="RateLimitExceeded")
                                    if retry_after is not None:
                                        e.retry_after = retry_after  # type: ignore[attr-defined]
                                    raise
                        tracker.set_success(False, error_type="RateLimitExceeded")
                        if retry_after is not None:
                            e.retry_after = retry_after  # type: ignore[attr-defined]
                        raise

                if self._should_fallback(e):
                    self._log_primary_unavailable(e)
                    fallback = self._get_fallback_client()
                    if fallback is not None:
                        self._log_fallback(e)
                        try:
                            result = await fallback.ainvoke_with_tools(messages, operation=operation)
                            tracker.set_fallback(True)
                            tracker.set_success(True)
                            return result
                        except Exception:
                            tracker.set_success(False, error_type=type(e).__name__)
                            logger.error("LLM call failed (primary and fallback): provider=%s, model=%s, operation=%s, error=%s", self.provider, self.model, operation, type(e).__name__)
                            raise

                tracker.set_success(False, error_type=type(e).__name__)
                logger.error("LLM call failed: provider=%s, model=%s, operation=%s, error=%s", self.provider, self.model, operation, type(e).__name__)
                raise

    def _is_rate_limit_error(self, error_msg: str) -> bool:
        """Check if error is a rate limit error for the current provider."""
        error_lower = error_msg.lower()
        if self.provider == "nvidia":
            # NVIDIA uses standard 429 and may include "rate limit" or "quota"
            return (
                "429" in error_msg
                or "rate limit" in error_lower
                or "quota" in error_lower
                or "too many requests" in error_lower
            )
        else:  # groq
            return (
                "429" in error_msg
                or "rate limit" in error_lower
                or "too many requests" in error_lower
            )

    @staticmethod
    def _status_code(exc: Exception) -> Optional[int]:
        for attr in ("status_code", "code", "http_status"):
            value = getattr(exc, attr, None)
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
        response = getattr(exc, "response", None)
        value = getattr(response, "status_code", None)
        if isinstance(value, int):
            return value
        return None

    def _is_timeout_or_connection_error(self, exc: Exception) -> bool:
        if isinstance(exc, (TimeoutError, ConnectionError, asyncio.TimeoutError)):
            return True
        name = type(exc).__name__.lower()
        msg = str(exc).lower()
        timeout_markers = ("timeout", "timed out", "deadline", "readtimeout", "connecttimeout")
        conn_markers = ("connection", "connecterror", "dns", "name or service not known", "unreachable", "reset by peer")
        return any(m in name or m in msg for m in timeout_markers + conn_markers)

    def _should_fallback(self, exc: Exception) -> bool:
        """Fallback on 429, selected 4xx (401/403/404/410), 5xx, timeout, or connection errors. Never on 400/422/other 4xx."""
        if self._is_rate_limit_error(str(exc)):
            return True
        status = self._status_code(exc)
        if status == 429:
            return True
        if status in FALLBACK_4XX_STATUS_CODES:
            return True
        if status is not None and 500 <= status <= 599:
            return True
        if status is not None and 400 <= status <= 499:
            return False
        return self._is_timeout_or_connection_error(exc)

    def _log_primary_unavailable(self, exc: Exception) -> None:
        """Log once per process per status code for known model/key unavailability."""
        status = self._status_code(exc)
        if status not in FALLBACK_4XX_STATUS_CODES:
            return
        if status in _logged_primary_unavailable_statuses:
            return
        _logged_primary_unavailable_statuses.add(status)
        logger.error(
            "Primary LLM unavailable (%s): check NVIDIA_MODEL and NVIDIA_API_KEY",
            status,
        )

    def _get_fallback_client(self) -> Optional["LLMClient"]:
        if not self._fallback_enabled:
            return None
        if self._fallback_client is None:
            try:
                self._fallback_client = LLMClient(provider="groq")
            except Exception as exc:
                logger.warning("LLM fallback unavailable: provider=groq error=%s", type(exc).__name__)
                return None
        return self._fallback_client

    def _log_fallback(self, exc: Exception) -> None:
        fallback = self._get_fallback_client()
        fallback_name = fallback.provider if fallback else "groq"
        logger.warning(
            "LLM fallback used: %s->%s (%s)",
            self.provider,
            fallback_name,
            type(exc).__name__,
        )

    async def ainvoke(
        self,
        messages: list[BaseMessage],
        response_model: Optional[Type[T]] = None,
        operation: str = "unknown",
    ) -> T | str:
        """
        Invoke the LLM asynchronously with optional structured output.

        Args:
            messages: List of messages to send to the LLM
            response_model: Optional Pydantic model for structured output
            operation: Name of the operation for metrics tracking

        Returns:
            Parsed response model if provided, otherwise raw string content

        Raises:
            ValueError: If structured output parsing fails
            Exception: If LLM call fails after retries
            RateLimitExceeded: If rate limit exceeded with retry_after > MAX_AUTO_RETRY_WAIT
        """
        async def _call() -> Any:
            if response_model:
                parser = PydanticOutputParser(pydantic_object=response_model)
                format_msg = parser.get_format_instructions()
                augmented_messages = list(messages)
                if augmented_messages and hasattr(augmented_messages[-1], "content"):
                    last_content = augmented_messages[-1].content
                    if isinstance(last_content, str):
                        augmented_messages[-1].content = f"{last_content}\n\n{format_msg}"
                response = await self.client.ainvoke(augmented_messages)
                # Strip thinking tags
                if hasattr(response, "content") and isinstance(response.content, str):
                    response.content = strip_thinking_tags(response.content)
                return parser.parse(response.content)
            else:
                response = await self.client.ainvoke(messages)
                if hasattr(response, "content") and isinstance(response.content, str):
                    response.content = strip_thinking_tags(response.content)
                return response.content

        async with track_llm_call(self.model, operation) as tracker:
            try:
                result = await _call()
                tracker.set_success(True)
                logger.debug("LLM provider answered: provider=%s model=%s operation=%s", self.provider, self.model, operation)
                logger.info("LLM call successful: model=%s, operation=%s, response_type=%s", self.model, operation, type(result).__name__)
                return result
            except Exception as e:
                error_msg = str(e)
                is_rate_limit = self._is_rate_limit_error(error_msg)

                if is_rate_limit:
                    retry_after = parse_retry_after(error_msg)
                    logger.warning(
                        "LLM rate limit hit: provider=%s, model=%s, operation=%s, retry_after=%ss",
                        self.provider,
                        self.model,
                        operation,
                        retry_after,
                    )

                    max_wait = MAX_PRIMARY_WAIT_WITH_FALLBACK if self._fallback_enabled else MAX_AUTO_RETRY_WAIT
                    if retry_after is not None and retry_after <= max_wait:
                        logger.info("Waiting %ss before retry (auto-retry)", retry_after)
                        await asyncio.sleep(retry_after)
                        try:
                            result = await _call()
                            tracker.set_success(True)
                            logger.debug("LLM provider answered: provider=%s model=%s operation=%s (after retry)", self.provider, self.model, operation)
                            logger.info("LLM call successful after rate limit retry: provider=%s, model=%s, operation=%s", self.provider, self.model, operation)
                            return result
                        except Exception as retry_e:
                            if self._should_fallback(retry_e):
                                self._log_primary_unavailable(retry_e)
                                fallback = self._get_fallback_client()
                                if fallback is not None:
                                    self._log_fallback(retry_e)
                                    try:
                                        result = await fallback.ainvoke(messages, response_model, operation=operation)
                                        tracker.set_fallback(True)
                                        tracker.set_success(True)
                                        return result
                                    except Exception:
                                        tracker.set_success(False, error_type=type(retry_e).__name__)
                                        raise
                            tracker.set_success(False, error_type=type(retry_e).__name__)
                            logger.error("LLM call failed after rate limit retry: provider=%s, model=%s, operation=%s, error=%s", self.provider, self.model, operation, type(retry_e).__name__)
                            raise
                    else:
                        if self._should_fallback(e):
                            self._log_primary_unavailable(e)
                            fallback = self._get_fallback_client()
                            if fallback is not None:
                                self._log_fallback(e)
                                try:
                                    result = await fallback.ainvoke(messages, response_model, operation=operation)
                                    tracker.set_fallback(True)
                                    tracker.set_success(True)
                                    return result
                                except Exception:
                                    tracker.set_success(False, error_type="RateLimitExceeded")
                                    if retry_after is not None:
                                        e.retry_after = retry_after  # type: ignore[attr-defined]
                                    raise
                        tracker.set_success(False, error_type="RateLimitExceeded")
                        if retry_after is not None:
                            e.retry_after = retry_after  # type: ignore[attr-defined]
                        raise

                if self._should_fallback(e):
                    self._log_primary_unavailable(e)
                    fallback = self._get_fallback_client()
                    if fallback is not None:
                        self._log_fallback(e)
                        try:
                            result = await fallback.ainvoke(messages, response_model, operation=operation)
                            tracker.set_fallback(True)
                            tracker.set_success(True)
                            return result
                        except Exception:
                            tracker.set_success(False, error_type=type(e).__name__)
                            logger.error("LLM call failed (primary and fallback): provider=%s, model=%s, operation=%s, error=%s", self.provider, self.model, operation, type(e).__name__)
                            raise

                tracker.set_success(False, error_type=type(e).__name__)
                logger.error("LLM call failed: provider=%s, model=%s, operation=%s, error=%s", self.provider, self.model, operation, type(e).__name__)
                raise

    async def ainvoke_with_fallback(
        self,
        messages: list[BaseMessage],
        response_model: Type[T],
        fallback_fn: callable,
        operation: str = "unknown",
    ) -> T:
        """
        Invoke LLM with structured output, falling back to a function on failure.
        """
        async with track_llm_call(self.model, operation) as tracker:
            try:
                result = await self.ainvoke(messages, response_model, operation=operation)
                tracker.set_success(True)
                return result
            except Exception as e:
                tracker.set_success(False, error_type=type(e).__name__)
                logger.warning(f"LLM call failed, using fallback: provider={self.provider}, model={self.model}, operation={operation}, error={e}")
                tracker.set_fallback(True)
                return await fallback_fn()


# Global client instance (lazy initialization)
_llm_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    """Get or create the global LLM client instance."""
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient()
    return _llm_client