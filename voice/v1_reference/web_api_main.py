"""FastAPI token endpoint for browser-only LiveKit access."""

import os
import secrets
from datetime import timedelta

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from livekit import api
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

load_dotenv()

TOKEN_TTL_SECONDS = 300


class TokenSettings(BaseModel):
    livekit_url: str = Field(min_length=8, max_length=512)
    livekit_api_key: str = Field(min_length=1, max_length=256)
    livekit_api_secret: str = Field(min_length=1, max_length=512)
    token_ttl_seconds: int = Field(default=TOKEN_TTL_SECONDS, ge=60, le=600)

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
            token_ttl_seconds=int(os.getenv("LIVEKIT_TOKEN_TTL_SECONDS", str(TOKEN_TTL_SECONDS))),
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="LiveKit token service is not configured correctly.",
        ) from exc


def create_session_token(settings: TokenSettings) -> SessionTokenResponse:
    """Mint a short-lived token scoped to one generated room and participant."""
    room_name = f"clinic-demo-{secrets.token_hex(12)}"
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


def create_app(settings: TokenSettings | None = None) -> FastAPI:
    app = FastAPI(title="Clinic Voice Demo API", docs_url=None, redoc_url=None)
    origins = [
        origin.strip()
        for origin in os.getenv(
            "WEB_ALLOWED_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["POST"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/session-token", response_model=SessionTokenResponse)
    def issue_session_token(_: StartSessionRequest) -> SessionTokenResponse:
        token_settings = settings or _settings_from_environment()
        try:
            return create_session_token(token_settings)
        except Exception as exc:
            # Keep signing/configuration details out of the public response.
            raise HTTPException(status_code=503, detail="Unable to issue a LiveKit session token.") from exc

    return app


app = create_app()
