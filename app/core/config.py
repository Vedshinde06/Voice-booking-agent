"""Application configuration using Pydantic Settings."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Appointment Agent API"
    app_version: str = "0.1.0"
    debug: bool = False

    # Environment: "development" | "production"
    environment: str = "development"

    # CORS origins (comma-separated)
    cors_origins: str = "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173"

    # Internal API key for CRUD endpoints in production
    internal_api_key: str = ""

    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent"
    database_echo: bool = False
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # Server
    host: str = "0.0.0.0"
    port: int = 8000

    # Logging
    log_level: str = "INFO"
    log_format: str = "json"

    # Backend API URL for agent tools (used when agent runs separately from API)
    backend_base_url: str = "http://localhost:8000"

    # LLM Provider
    llm_provider: str = "nvidia"  # "nvidia" | "groq"

    # NVIDIA NIM
    nvidia_api_key: str = ""
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_temperature: float = 0.2
    nvidia_max_tokens: int = 400
    nvidia_timeout: int = 30

    # Groq LLM
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_temperature: float = 0.0
    groq_max_tokens: int = 1000
    groq_timeout: int = 30

    # LiveKit
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_token_ttl_seconds: int = 300

    # Rate limits (production only; development ignores these)
    daily_chat_turn_cap: int = 300
    daily_voice_turn_cap: int = 400
    daily_voice_session_cap: int = 15
    max_turns_per_session: int = 60
    chat_rate_per_minute: int = 15
    token_rate_per_10_min: int = 4
    trust_proxy_headers: bool = False

    # Checkpointer
    # "1"/true = in-memory. "0"/false = Postgres. Unset/empty = in-memory in development, Postgres in production.
    use_memory_checkpointer: str = ""

    # LLM fallback
    # "groq" uses GROQ_* when the primary provider fails with 429/5xx/timeout/connection error.
    # "none" disables fallback. Default is resolved at runtime (groq when GROQ_API_KEY is set).
    llm_fallback_provider: str = ""

    # Patient OTP / session
    otp_mode: str = "demo"  # "demo" | "disabled"
    secret_key: str = ""  # required in production for HMAC of OTP codes

    def resolved_llm_fallback_provider(self) -> str:
        """Return the effective fallback provider ("groq" or "none")."""
        value = (self.llm_fallback_provider or "").strip().lower()
        if value in {"groq", "none"}:
            return value
        return "groq" if self.groq_api_key else "none"

    def is_production(self) -> bool:
        return self.environment == "production"

    def get_cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()