"""Shared HTTP client for agent tools to call the FastAPI backend."""
import httpx
from app.core.config import get_settings
import os


def get_http_client() -> httpx.AsyncClient:
    """Create an async HTTP client with timeout and retry configuration."""
    # Use environment variable for base URL (set at startup)
    base_url = os.environ.get("BACKEND_BASE_URL")
    if not base_url:
        settings = get_settings()
        base_url = settings.backend_base_url

    headers = {}
    # Send internal API key if configured (for production CRUD access)
    settings = get_settings()
    if settings.internal_api_key:
        headers["X-Internal-Key"] = settings.internal_api_key

    return httpx.AsyncClient(
        base_url=base_url,
        headers=headers,
        timeout=httpx.Timeout(10.0, connect=5.0),
        limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
    )


class BackendAPIError(Exception):
    """Raised when the backend API returns an error response."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Backend API error ({status_code}): {detail}")