"""
LiveKit token endpoint for voice agent access.

Adapted from voice/v1_reference/web_api_main.py.
"""
import os
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from livekit import api
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import get_settings
from app.core.database import get_db
from app.services.usage import consume
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api", tags=["Voice"])

DEFAULT_TOKEN_TTL_SECONDS = 300


class TokenSettings(BaseModel):
    livekit_url: str = Field(min_length=8, max_length=512)
    livekit_api_key: str = Field(min_length=1, max_length=256)
    livekit_api_secret: str = Field(min_length=1, max_length=512)
    token_ttl_seconds: int = Field(default=DEFAULT_TOKEN_TTL_SECONDS, ge=60, le=600)

    @field_validator("livekit_url")
    @classmethod
    def validate_livekit_url(cls, value: str) -> str:
        if not value.startswith(("wss://", "ws://")):
            raise ValueError("LiveKit URL must use ws:// or wss://")
        return value.rstrip("/")


class StartSessionRequest(BaseModel):
    """An intentionally empty request: clients cannot choose token scope."""

    model_config = ConfigDict(extra="forbid")


class SessionTokenResponse(BaseModel):
    server_url: str
    token: str
    room_name: str
    participant_identity: str
    expires_in: int


def _settings_from_environment() -> TokenSettings:
    try:
        return TokenSettings(
            livekit_url=os.getenv("LIVEKIT_URL", ""),
            livekit_api_key=os.getenv("LIVEKIT_API_KEY", ""),
            livekit_api_secret=os.getenv("LIVEKIT_API_SECRET", ""),
            token_ttl_seconds=int(os.getenv("LIVEKIT_TOKEN_TTL_SECONDS", str(DEFAULT_TOKEN_TTL_SECONDS))),
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LiveKit token service is not configured correctly.",
        ) from exc


def create_session_token(settings: TokenSettings) -> SessionTokenResponse:
    """Mint a short-lived token scoped to one generated room and participant."""
    room_name = f"booking-voice-{secrets.token_hex(12)}"
    identity = f"visitor-{secrets.token_hex(10)}"
    token = (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity)
        .with_name("Demo visitor")
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_publish_sources=["microphone"],
                can_subscribe=True,
                can_publish_data=False,
            )
        )
        .with_ttl(timedelta(seconds=settings.token_ttl_seconds))
        .to_jwt()
    )
    return SessionTokenResponse(
        server_url=settings.livekit_url,
        token=token,
        room_name=room_name,
        participant_identity=identity,
        expires_in=settings.token_ttl_seconds,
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
    "/session-token",
    response_model=SessionTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Issue a LiveKit session token for voice agent",
)
async def issue_session_token(
    _: StartSessionRequest,
    db: AsyncSession = Depends(get_db),
) -> SessionTokenResponse:
    """
    Issue a short-lived LiveKit token for a voice session.

    Returns a token scoped to a newly generated room with microphone-only publish permissions.
    The token expires in LIVEKIT_TOKEN_TTL_SECONDS (default 300, range 60-600).

    Requires LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET environment variables.

    Rate limits (production only):
    - Daily voice session cap (DAILY_VOICE_SESSION_CAP)
    """
    settings = get_settings()
    is_prod = settings.environment == "production"

    # --- Daily voice session cap ---
    if is_prod:
        allowed = await consume(db, "voice_session", settings.daily_voice_session_cap)
        if not allowed:
            retry_after = _retry_after_seconds()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="The daily voice demo limit has been reached. Please try again tomorrow.",
                headers={"Retry-After": str(retry_after)},
            )

    token_settings = _settings_from_environment()
    try:
        return create_session_token(token_settings)
    except Exception as exc:
        # Keep signing/configuration details out of the public response.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to issue a LiveKit session token.",
        ) from exc