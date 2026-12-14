"""
One turn at a time per call (session id).

In-process asyncio locks: production runs a single uvicorn process
(Dockerfile: --workers 1; the in-memory rate and OTP limiters rely on the
same). With more than one process this would need a Postgres advisory lock.

- A turn waits at most `timeout` seconds for the previous turn of the same
  session. On timeout it logs a warning and runs without the lock (fail open),
  so a stuck turn can never freeze a call.
- The lock is always released (exceptions, cancellation).
- An entry is removed as soon as no turn holds or waits on it, so the
  registry does not grow with finished sessions.
- Logs contain no session id or personal data.
"""
import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import AsyncIterator

from app.observability.logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class _Entry:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0  # turns holding or waiting on this lock


class SessionTurnLocks:
    """Registry of per-session turn locks."""

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}

    def __len__(self) -> int:
        return len(self._entries)

    @asynccontextmanager
    async def hold(self, session_id: str, timeout: float) -> AsyncIterator[bool]:
        """Hold the session's turn lock; yields True if held, False if it timed out."""
        entry = self._entries.get(session_id)
        if entry is None:
            entry = _Entry()
            self._entries[session_id] = entry
        entry.users += 1
        acquired = False
        try:
            contended = entry.lock.locked()
            started = time.monotonic()
            try:
                await asyncio.wait_for(entry.lock.acquire(), timeout=timeout)
                acquired = True
            except TimeoutError:
                logger.warning(
                    "turn lock wait timed out, continuing without lock: waited_ms=%d",
                    int((time.monotonic() - started) * 1000),
                )
            if acquired and contended:
                logger.info(
                    "turn waited for previous turn, waited_ms=%d",
                    int((time.monotonic() - started) * 1000),
                )
            yield acquired
        finally:
            if acquired:
                entry.lock.release()
            entry.users -= 1
            if entry.users == 0 and self._entries.get(session_id) is entry:
                del self._entries[session_id]


# Process-wide registry used by BookingAgent.chat
session_turn_locks = SessionTurnLocks()
