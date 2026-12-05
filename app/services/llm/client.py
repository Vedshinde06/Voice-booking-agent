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
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import get_settings
from app.observability.llm_metrics import track_llm_call
from app.tools.booking_tools import TOOLS

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Max wait time for auto-retry on rate limit (seconds)
MAX_AUTO_RETRY_WAIT = 60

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

    def _create_client(self) -> BaseChatModel:
        """Create the appropriate chat model based on provider."""
        if self.provider == "nvidia":
            # Use ChatOpenAI with NVIDIA's OpenAI-compatible endpoint
            from langchain_openai import ChatOpenAI
            # Disable reasoning/thinking for nemotron models
            model_kwargs = {}
            if "nemotron" in self.model.lower():
                model_kwargs["extra_body"] = {"chat_template_kwargs": {"thinking": False}}
            # Only pass model_kwargs if not empty to avoid langchain bug with None
            kwargs = {
                "api_key": self.api_key,
                "model": self.model,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                "timeout": self.timeout,
                "base_url": self.base_url,
            }
            if model_kwargs:
                kwargs["model_kwargs"] = model_kwargs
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
            # Strip thinking tags from content if present
            if hasattr(response, "content") and isinstance(response.content, str):
                response.content = strip_thinking_tags(response.content)
            return response

        # Track metrics
        async with track_llm_call(self.model, operation) as tracker:
            try:
                result = await _call()
                tracker.set_success(True)
                logger.info(f"LLM call successful: model={self.model}, operation={operation}, response_type={type(result).__name__}")
                return result
            except Exception as e:
                error_msg = str(e)
                is_rate_limit = self._is_rate_limit_error(error_msg)

                if is_rate_limit:
                    retry_after = parse_retry_after(error_msg)
                    logger.warning(
                        f"LLM rate limit hit: provider={self.provider}, model={self.model}, operation={operation}, "
                        f"retry_after={retry_after}s"
                    )

                    if retry_after is not None and retry_after <= MAX_AUTO_RETRY_WAIT:
                        logger.info(f"Waiting {retry_after}s before retry (auto-retry)")
                        await asyncio.sleep(retry_after)
                        try:
                            result = await _call()
                            tracker.set_success(True)
                            logger.info(f"LLM call successful after rate limit retry: provider={self.provider}, model={self.model}, operation={operation}")
                            return result
                        except Exception as retry_e:
                            tracker.set_success(False, error_type=type(retry_e).__name__)
                            logger.error(f"LLM call failed after rate limit retry: provider={self.provider}, model={self.model}, operation={operation}, error={retry_e}")
                            raise
                    else:
                        tracker.set_success(False, error_type="RateLimitExceeded")
                        if retry_after is not None:
                            e.retry_after = retry_after  # type: ignore[attr-defined]
                        raise

                tracker.set_success(False, error_type=type(e).__name__)
                logger.error(f"LLM call failed: provider={self.provider}, model={self.model}, operation={operation}, error={e}")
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
                logger.info(f"LLM call successful: model={self.model}, operation={operation}, response_type={type(result).__name__}")
                return result
            except Exception as e:
                error_msg = str(e)
                is_rate_limit = self._is_rate_limit_error(error_msg)

                if is_rate_limit:
                    retry_after = parse_retry_after(error_msg)
                    logger.warning(
                        f"LLM rate limit hit: provider={self.provider}, model={self.model}, operation={operation}, "
                        f"retry_after={retry_after}s"
                    )

                    if retry_after is not None and retry_after <= MAX_AUTO_RETRY_WAIT:
                        logger.info(f"Waiting {retry_after}s before retry (auto-retry)")
                        await asyncio.sleep(retry_after)
                        try:
                            result = await _call()
                            tracker.set_success(True)
                            logger.info(f"LLM call successful after rate limit retry: provider={self.provider}, model={self.model}, operation={operation}")
                            return result
                        except Exception as retry_e:
                            tracker.set_success(False, error_type=type(retry_e).__name__)
                            logger.error(f"LLM call failed after rate limit retry: provider={self.provider}, model={self.model}, operation={operation}, error={retry_e}")
                            raise
                    else:
                        tracker.set_success(False, error_type="RateLimitExceeded")
                        if retry_after is not None:
                            e.retry_after = retry_after  # type: ignore[attr-defined]
                        raise

                tracker.set_success(False, error_type=type(e).__name__)
                logger.error(f"LLM call failed: provider={self.provider}, model={self.model}, operation={operation}, error={e}")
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