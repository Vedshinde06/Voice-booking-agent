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
    backend_url: str = "http://localhost:8000"

    # Groq LLM
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    groq_temperature: float = 0.0
    groq_max_tokens: int = 1000
    groq_timeout: int = 30


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()