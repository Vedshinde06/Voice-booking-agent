"""
LLM Client wrapper for Groq with timeout, retry, and error handling.

Provides a unified interface for LLM calls with structured output support.
"""
import asyncio
import logging
from typing import Any, Optional, Type, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_groq import ChatGroq
from pydantic import BaseModel
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import get_settings
from app.observability.llm_metrics import track_llm_call
from app.tools.booking_tools import BOOKING_TOOLS

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMClient:
    """
    Wrapper around ChatGroq with timeout, retry, and structured output support.

    Features:
    - Configurable timeout
    - Exponential backoff retry
    - Structured output via Pydantic models
    - Token usage logging
    - Metrics tracking (latency, tokens, success/fallback rates)
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        timeout: Optional[int] = None,
    ):
        settings = get_settings()
        self.api_key = api_key or settings.groq_api_key
        self.model = model or settings.groq_model
        self.temperature = temperature if temperature is not None else settings.groq_temperature
        self.max_tokens = max_tokens or settings.groq_max_tokens
        self.timeout = timeout or settings.groq_timeout

        if not self.api_key:
            raise ValueError("GROQ_API_KEY is required but not set")

        self._client: Optional[ChatGroq] = None

    @property
    def client(self) -> ChatGroq:
        """Lazy initialization of ChatGroq client."""
        if self._client is None:
            self._client = ChatGroq(
                api_key=self.api_key,
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                timeout=self.timeout,
            )
        return self._client

    @property
    def client_with_tools(self) -> ChatGroq:
        """Get ChatGroq client with booking tools bound."""
        client = self.client
        return client.bind_tools(BOOKING_TOOLS)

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
        """
        async def _call() -> Any:
            if response_model:
                parser = PydanticOutputParser(pydantic_object=response_model)
                # Add format instructions to the last message
                format_msg = parser.get_format_instructions()
                # Create a new message list with format instructions
                augmented_messages = list(messages)
                if augmented_messages and hasattr(augmented_messages[-1], "content"):
                    # Append format instructions to the last message
                    last_content = augmented_messages[-1].content
                    if isinstance(last_content, str):
                        augmented_messages[-1].content = f"{last_content}\n\n{format_msg}"
                response = await self.client.ainvoke(augmented_messages)
                return parser.parse(response.content)
            else:
                response = await self.client.ainvoke(messages)
                return response.content

        # Retry with exponential backoff
        retrying = AsyncRetrying(
            stop=stop_after_attempt(2),  # Initial + 1 retry
            wait=wait_exponential(multiplier=1, min=1, max=5),
            retry=retry_if_exception_type(Exception),
            reraise=True,
        )

        # Track metrics
        async with track_llm_call(self.model, operation) as tracker:
            try:
                result = await retrying(_call)
                tracker.set_success(True)
                logger.info(f"LLM call successful: model={self.model}, operation={operation}, response_type={type(result).__name__}")
                return result
            except Exception as e:
                tracker.set_success(False, error_type=type(e).__name__)
                logger.error(f"LLM call failed after retries: model={self.model}, operation={operation}, error={e}")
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

        Args:
            messages: List of messages to send to the LLM
            response_model: Pydantic model for structured output
            fallback_fn: Function to call if LLM fails (should return response_model)
            operation: Name of the operation for metrics tracking

        Returns:
            Parsed response model
        """
        async with track_llm_call(self.model, operation) as tracker:
            try:
                result = await self.ainvoke(messages, response_model, operation=operation)
                tracker.set_success(True)
                return result
            except Exception as e:
                tracker.set_success(False, error_type=type(e).__name__)
                logger.warning(f"LLM call failed, using fallback: model={self.model}, operation={operation}, error={e}")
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