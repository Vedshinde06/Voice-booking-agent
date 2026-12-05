import os
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # LiveKit Configuration
    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: str

    # LLM Configuration
    groq_api_key: str
    groq_model: str = "openai/gpt-oss-120b"
    groq_reasoning_effort: str = "low"

    # Turn handling
    endpointing_min_delay: float = 0.5
    endpointing_max_delay: float = 2.0
    preemptive_generation: bool = False
    user_away_timeout: float = 8.0
    idle_nudge_count: int = 2
    max_call_seconds: float = 600.0

    # Voice Configuration
    stt_model: str = "deepgram/nova-3"
    stt_language: str = "en-IN"
    tts_model: str = "inworld/inworld-tts-2"
    tts_voice: str = "Ashley"


settings = Settings()

# Set environment variables for LiveKit
os.environ.setdefault("LIVEKIT_URL", settings.livekit_url)
os.environ.setdefault("LIVEKIT_API_KEY", settings.livekit_api_key)
os.environ.setdefault("LIVEKIT_API_SECRET", settings.livekit_api_secret)
os.environ.setdefault("GROQ_API_KEY", settings.groq_api_key)
