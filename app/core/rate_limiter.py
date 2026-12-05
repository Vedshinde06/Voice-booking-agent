"""In-memory sliding-window rate limiter (best effort)."""
import asyncio
import time
from collections import deque
from typing import Deque, Dict, Tuple

from app.core.config import get_settings


class SlidingWindowRateLimiter:
    """
    Sliding window rate limiter using a dict of deques.

    Best effort - not distributed, not persistent. Suitable for single-instance
    demo protection.
    """

    def __init__(self):
        self._windows: Dict[str, Deque[float]] = {}
        self._lock = asyncio.Lock()

    def _get_window(self, key: str) -> Deque[float]:
        """Get or create window for key (must be called with lock held)."""
        if key not in self._windows:
            self._windows[key] = deque()
        return self._windows[key]

    def _prune(self, window: Deque[float], window_seconds: int) -> None:
        """Remove timestamps older than the window."""
        cutoff = time.time() - window_seconds
        while window and window[0] < cutoff:
            window.popleft()

    async def check_and_consume(self, key: str, limit: int, window_seconds: int) -> Tuple[bool, int]:
        """
        Check if the key has exceeded the rate limit and consume one slot.

        Args:
            key: Rate limit key (e.g., IP address)
            limit: Maximum requests allowed in the window
            window_seconds: Time window in seconds

        Returns:
            (allowed, retry_after_seconds)
            - allowed: True if request is allowed, False if rate limited
            - retry_after_seconds: Seconds until the oldest request expires (0 if allowed)
        """
        now = time.time()
        async with self._lock:
            window = self._get_window(key)
            self._prune(window, window_seconds)

            if len(window) >= limit:
                # Rate limited - calculate retry-after
                oldest = window[0]
                retry_after = int(oldest + window_seconds - now) + 1
                return False, max(retry_after, 1)

            # Allow request
            window.append(now)
            return True, 0

    async def cleanup_expired(self, max_age_seconds: int = 3600) -> None:
        """Remove windows that haven't been used recently."""
        cutoff = time.time() - max_age_seconds
        async with self._lock:
            keys_to_delete = [
                key for key, window in self._windows.items()
                if not window or window[-1] < cutoff
            ]
            for key in keys_to_delete:
                del self._windows[key]


# Global limiter instance
_limiter: SlidingWindowRateLimiter | None = None


def get_rate_limiter() -> SlidingWindowRateLimiter:
    """Get the global rate limiter instance."""
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowRateLimiter()
    return _limiter


def get_client_ip(request) -> str:
    """
    Extract client IP from request.

    If TRUST_PROXY_HEADERS is true, use the RIGHT-MOST entry of X-Forwarded-For.
    The left-most entry is spoofable by clients (they can send any X-Forwarded-For).
    The right-most entry is added by the last trusted proxy in the chain.
    """
    settings = get_settings()

    if settings.trust_proxy_headers:
        xff = request.headers.get("X-Forwarded-For")
        if xff:
            # Split by comma, strip whitespace, take the RIGHT-MOST (last) entry
            # which was added by our trusted proxy
            ips = [ip.strip() for ip in xff.split(",")]
            if ips:
                return ips[-1]

    # Fallback to direct client host
    if request.client:
        return request.client.host
    return "unknown"