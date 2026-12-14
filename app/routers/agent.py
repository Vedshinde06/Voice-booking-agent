"""
API router for the Booking Agent chat endpoint.
"""
import re
import traceback
import secrets
from typing import Literal, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from app.agents.booking_agent import booking_agent
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limiter import get_rate_limiter, get_client_ip
from app.observability.logging_config import get_logger
from app.services.llm import warmup
from app.services.usage import consume
from app.utils.fingerprint import fingerprint
from app.schemas.booking import BookingEnriched
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)

router = APIRouter(prefix="/agent", tags=["Agent"])


class ChatRequest(BaseModel):
    """Request model for agent chat."""

    message: str = Field(..., description="User's message")
    session_id: str = Field(..., description="Unique session identifier")
    user_id: Optional[int] = Field(default=None, description="User ID (optional)")
    provider_id: Optional[int] = Field(default=None, description="Pre-selected provider ID")
    service_id: Optional[int] = Field(default=None, description="Pre-selected service ID")
    channel: Literal["text", "voice"] = Field(default="text", description="Channel type: text or voice")

    @field_validator("message")
    @classmethod
    def validate_message(cls, v: str) -> str:
        """Validate message length after stripping whitespace."""
        stripped = v.strip()
        if len(stripped) < 1:
            raise ValueError("Message must not be empty")
        if len(stripped) > 500:
            raise ValueError("Message must not exceed 500 characters")
        return stripped

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, v: str) -> str:
        """Validate session_id format: 8-64 chars, only letters, digits, hyphen, underscore."""
        if len(v) < 8:
            raise ValueError("Session ID must be at least 8 characters")
        if len(v) > 64:
            raise ValueError("Session ID must not exceed 64 characters")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", v):
            raise ValueError("Session ID must contain only letters, digits, hyphen, and underscore")
        return v


class ChatResponse(BaseModel):
    """Response model for agent chat."""
    response: str = Field(..., description="Agent's response message")
    step: str = Field(..., description="Current step in conversation flow")
    slots: list = Field(default_factory=list, description="Available slots offered")
    booking: BookingEnriched | None = Field(default=None, description="Booking confirmation if completed")
    selected_slot: dict | None = Field(default=None, description="User's selected slot")
    availability: dict | None = Field(default=None, description="Full availability response")
    provider_id: Optional[int] = Field(default=None, description="Selected provider ID")
    service_id: Optional[int] = Field(default=None, description="Selected service ID")


class VoiceChatResponse(ChatResponse):
    """Voice-channel response: ChatResponse plus the hang-up signal for the worker."""
    end_call: bool = Field(default=False, description="Voice only: end the call after speaking this reply")


def _require_voice_internal_key(settings, x_internal_key: Optional[str]) -> None:
    """Production only: the voice worker must send the right X-Internal-Key, else 401."""
    if settings.environment != "production":
        return
    if not x_internal_key or not secrets.compare_digest(x_internal_key, settings.internal_api_key):
        logger.warning(
            "voice key rejected: provided %s expected %s",
            fingerprint(x_internal_key),
            fingerprint(settings.internal_api_key),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing internal API key",
        )


def _retry_after_seconds() -> int:
    """Calculate seconds until midnight IST (next day reset)."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    IST = ZoneInfo("Asia/Kolkata")
    now = datetime.now(IST)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((midnight - now).total_seconds()) + 1


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Chat with the booking agent",
)
async def chat_with_agent(
    request: ChatRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
    x_internal_key: Optional[str] = Header(default=None, alias="X-Internal-Key"),
) -> ChatResponse:
    """
    Chat with the booking agent.

    The agent will guide the user through the booking flow:
    1. Collect required info (provider, service, date)
    2. Check availability
    3. Offer slots
    4. Book selected slot
    5. Confirm booking

    Session state is persisted via the session_id.

    Rate limits (production only):
    - Daily caps per kind (chat_turn, voice_turn)
    - Per-session turn cap (MAX_TURNS_PER_SESSION)
    - Per-IP rate limits (CHAT_RATE_PER_MINUTE for text)
    - Voice channel requires X-Internal-Key
    """
    settings = get_settings()
    is_prod = settings.environment == "production"

    # --- Voice channel requires X-Internal-Key in production ---
    if request.channel == "voice":
        _require_voice_internal_key(settings, x_internal_key)

    # --- Per-IP rate limit (text channel only) ---
    if is_prod and request.channel == "text":
        client_ip = get_client_ip(http_request)
        limiter = get_rate_limiter()
        allowed, retry_after = await limiter.check_and_consume(
            f"chat_ip:{client_ip}",
            settings.chat_rate_per_minute,
            60,
        )
        if not allowed:
            logger.warning("Per-IP rate limit exceeded: ip=%s", client_ip)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(retry_after)},
            )

    # --- Daily caps ---
    if is_prod:
        if request.channel == "text":
            daily_allowed = await consume(db, "chat_turn", settings.daily_chat_turn_cap)
        else:
            daily_allowed = await consume(db, "voice_turn", settings.daily_voice_turn_cap)

        if not daily_allowed:
            retry_after = _retry_after_seconds()
            logger.warning("Daily cap exceeded: channel=%s, session_id=%s...", request.channel, request.session_id[:8])
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="The daily demo limit has been reached. Please try again tomorrow.",
                headers={"Retry-After": str(retry_after)},
            )

    # --- Per-session cap ---
    if is_prod:
        session_allowed = await consume(db, f"session:{request.session_id}", settings.max_turns_per_session)
        if not session_allowed:
            logger.warning("Session cap exceeded: session_id=%s...", request.session_id[:8])
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="This conversation reached its length limit. Please start a new one.",
                headers={"Retry-After": "0"},  # Session cap doesn't reset at midnight
            )

    # Log without message text or personal data
    logger.info(
        "Agent chat request: session_id=%s..., message_len=%d, channel=%s",
        request.session_id[:8],
        len(request.message),
        request.channel,
    )
    try:
        result = await booking_agent.chat(
            message=request.message,
            session_id=request.session_id,
            user_id=request.user_id,
            provider_id=request.provider_id,
            service_id=request.service_id,
            channel=request.channel,
        )
        logger.info("Agent chat success: session_id=%s..., step=%s", request.session_id[:8], result.get("step"))
        end_call = bool(result.pop("end_call", False))
        if request.channel == "voice":
            # Returned directly so response_model=ChatResponse does not drop end_call
            if end_call:
                logger.info("Agent chat end_call: session_id=%s...", request.session_id[:8])
            return JSONResponse(
                content=VoiceChatResponse(**result, end_call=end_call).model_dump(mode="json")
            )
        return ChatResponse(**result)
    except Exception as e:
        error_msg = str(e).lower()

        # Check for retry_after attribute (set by LLM client for rate limits)
        retry_after = getattr(e, "retry_after", None)

        # Map LLM rate limits and timeouts to 503
        if any(keyword in error_msg for keyword in ["429", "rate limit", "too many requests", "timeout", "timed out"]):
            logger.warning("LLM error (rate limit/timeout): session_id=%s...", request.session_id[:8])
            if retry_after is not None:
                detail = f"The booking service is temporarily unavailable. Please try again in about {int(retry_after)} seconds."
            else:
                detail = "The booking service is temporarily unavailable. Please try again in a moment."
            raise HTTPException(
                status_code=503,
                detail=detail
            )

        # For other LLM errors, also return 503
        if "groq" in error_msg or "llm" in error_msg or "openai" in error_msg:
            logger.warning("LLM error: session_id=%s...", request.session_id[:8])
            raise HTTPException(
                status_code=503,
                detail="The booking service is temporarily unavailable. Please try again later."
            )

        logger.error("Agent chat failed: session_id=%s..., error=%s", request.session_id[:8], e)
        raise HTTPException(status_code=500, detail=f"Internal error: {str(e)}")


@router.post(
    "/warmup",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Warm the chat model at the start of a voice call",
)
async def warmup_model(
    background_tasks: BackgroundTasks,
    x_internal_key: Optional[str] = Header(default=None, alias="X-Internal-Key"),
) -> dict:
    """
    Voice worker only, same internal-key auth as voice /agent/chat.

    Returns 202 at once; one tiny model request runs in the background, at most
    once per WARMUP_COOLDOWN_SECONDS for the whole process. No session state, no
    turn lock, no usage counters.
    """
    _require_voice_internal_key(get_settings(), x_internal_key)
    if warmup.claim_warmup_slot():
        background_tasks.add_task(warmup.run_warmup)
    return {"status": "accepted"}


@router.delete(
    "/session/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Clear agent session",
)
async def clear_session(session_id: str) -> None:
    """
    Clear a session's conversation history.

    This forces a fresh start on the next chat with the same session_id.
    """
    # Note: InMemorySaver doesn't have a delete method.
    # For production, use a persistent checkpointer (Redis, PostgreSQL).
    pass