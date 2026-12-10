"""Configuration for the voice worker, loaded from environment variables."""

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: str
    backend_base_url: str
    backend_timeout_seconds: float
    internal_api_key: str
    stt_model: str
    stt_language: str
    tts_model: str
    tts_voice: str
    endpointing_min_delay: float
    endpointing_max_delay: float
    user_away_timeout: float
    idle_nudge_count: int
    max_call_seconds: float
    filler_after_seconds: float


def load_config() -> Config:
    return Config(
        livekit_url=os.getenv("LIVEKIT_URL", ""),
        livekit_api_key=os.getenv("LIVEKIT_API_KEY", ""),
        livekit_api_secret=os.getenv("LIVEKIT_API_SECRET", ""),
        backend_base_url=os.getenv("BACKEND_BASE_URL", "http://localhost:8000"),
        backend_timeout_seconds=float(os.getenv("BACKEND_TIMEOUT_SECONDS", "45")),
        internal_api_key=os.getenv("INTERNAL_API_KEY", ""),
        stt_model=os.getenv("STT_MODEL", "deepgram/nova-3"),
        stt_language=os.getenv("STT_LANGUAGE", "en-IN"),
        tts_model=os.getenv("TTS_MODEL", "inworld/inworld-tts-2"),
        tts_voice=os.getenv("TTS_VOICE", "Ashley"),
        endpointing_min_delay=float(os.getenv("ENDPOINTING_MIN_DELAY", "0.5")),
        endpointing_max_delay=float(os.getenv("ENDPOINTING_MAX_DELAY", "2.0")),
        user_away_timeout=float(os.getenv("USER_AWAY_TIMEOUT", "8")),
        idle_nudge_count=int(os.getenv("IDLE_NUDGE_COUNT", "2")),
        max_call_seconds=float(os.getenv("MAX_CALL_SECONDS", "300")),
        filler_after_seconds=float(os.getenv("FILLER_AFTER_SECONDS", "3.0")),
    )


settings = load_config()