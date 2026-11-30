"""Shared HTTP client for agent tools to call the FastAPI backend."""
import httpx
from app.core.config import get_settings


def get_http_client() -> httpx.AsyncClient:
    """Create an async HTTP client with timeout and retry configuration."""
    settings = get_settings()
    return httpx.AsyncClient(
        base_url=settings.backend_url,
        timeout=httpx.Timeout(10.0, connect=5.0),
        limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
    )


class BackendAPIError(Exception):
    """Raised when the backend API returns an error response."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Backend API error ({status_code}): {detail}")