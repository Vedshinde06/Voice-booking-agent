"""
Checkpointer for LangGraph conversation persistence.

Provides both PostgreSQL (production) and in-memory (development) options.
"""
from contextlib import AsyncExitStack
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.base import BaseCheckpointSaver

# Optional import for PostgreSQL checkpointer
try:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    POSTGRES_AVAILABLE = True
except ImportError:
    AsyncPostgresSaver = None
    POSTGRES_AVAILABLE = False

from app.core.config import get_settings
from app.core.database import redact_database_url
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# Global checkpointer instance and its context manager
_checkpointer: Optional[BaseCheckpointSaver] = None
_checkpointer_cm: Optional[AsyncExitStack] = None
_checkpointer_type: str = "unknown"  # "memory" | "postgres" | "unknown"


def _use_memory_checkpointer() -> bool:
    """Return True when the in-memory checkpointer should be used.

    - "1/true/yes": in-memory
    - "0/false/no": Postgres
    - unset/empty: in-memory in development, Postgres in production
    """
    settings = get_settings()
    value = (settings.use_memory_checkpointer or "").strip().lower()
    if value in {"1", "true", "yes"}:
        return True
    if value in {"0", "false", "no"}:
        return False
    # Unset/default: keep dev default as in-memory; prod defaults to Postgres.
    return not settings.is_production()


def get_checkpointer_database_url(database_url: str) -> str:
    """Build a psycopg-compatible URL for the Postgres checkpointer.

    - Converts postgresql+asyncpg:// (or postgres://) to postgresql://.
    - Removes channel_binding (not used by psycopg here).
    - Ensures sslmode=require for non-local hosts so hosted Postgres (Neon) works.
    """
    raw = (database_url or "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    if raw.startswith("postgresql+asyncpg://"):
        raw = "postgresql://" + raw[len("postgresql+asyncpg://") :]

    parts = urlsplit(raw)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() != "channel_binding"]
    host = (parts.hostname or "").lower()
    local_hosts = {"localhost", "127.0.0.1", "::1", "postgres", "db", "database"}
    has_sslmode = any(k.lower() == "sslmode" for k, _ in query)
    if host not in local_hosts and not has_sslmode:
        query.append(("sslmode", "require"))

    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment))


async def init_checkpointer() -> BaseCheckpointSaver:
    """
    Initialize the global checkpointer instance.

    Production: requires PostgreSQL checkpointer and fails startup on errors.
    Development: uses in-memory when configured; if Postgres is configured but fails,
    logs an error and falls back to in-memory.
    """
    global _checkpointer, _checkpointer_cm, _checkpointer_type
    settings = get_settings()
    use_memory = _use_memory_checkpointer()

    if use_memory:
        logger.info("Using in-memory checkpointer (configured)")
        _checkpointer = MemorySaver()
        _checkpointer_type = "memory"
        return _checkpointer

    # Postgres requested
    if not POSTGRES_AVAILABLE:
        message = (
            "PostgreSQL checkpointer is required but langgraph-checkpoint-postgres / psycopg "
            "is not installed. Install the Postgres checkpointer dependencies or set "
            "USE_MEMORY_CHECKPOINTER=1 for development."
        )
        if settings.is_production():
            raise RuntimeError(message)
        logger.error("%s Falling back to in-memory checkpointer (development only).", message)
        _checkpointer = MemorySaver()
        _checkpointer_type = "memory"
        return _checkpointer

    db_uri = get_checkpointer_database_url(settings.database_url)
    redacted = redact_database_url(db_uri)
    logger.info("Using PostgreSQL checkpointer (db=%s)", redacted)

    try:
        cm = AsyncExitStack()
        checkpointer = await cm.enter_async_context(AsyncPostgresSaver.from_conn_string(db_uri))
        await checkpointer.setup()
        _checkpointer_cm = cm
        _checkpointer = checkpointer
        _checkpointer_type = "postgres"
        logger.info("PostgreSQL checkpointer initialized")
        return _checkpointer
    except Exception as exc:
        # Never leak credentials; log type + redacted URL only.
        message = (
            f"Failed to initialize PostgreSQL checkpointer ({type(exc).__name__}) for {redacted}. "
            "Check DATABASE_URL and database availability."
        )
        if settings.is_production():
            raise RuntimeError(message) from exc
        logger.error("%s Falling back to in-memory checkpointer (development only).", message)
        _checkpointer = MemorySaver()
        _checkpointer_cm = None
        _checkpointer_type = "memory"
        return _checkpointer


async def close_checkpointer() -> None:
    """Close the global checkpointer connection pool."""
    global _checkpointer, _checkpointer_cm, _checkpointer_type
    if _checkpointer_cm is not None:
        await _checkpointer_cm.aclose()
        _checkpointer_cm = None
        _checkpointer = None
        _checkpointer_type = "unknown"
        logger.info("PostgreSQL checkpointer closed")
    elif _checkpointer is not None:
        # MemorySaver doesn't need explicit closing
        _checkpointer = None
        _checkpointer_type = "unknown"
        logger.info("In-memory checkpointer closed")


def get_checkpointer_status() -> str:
    """Return the active checkpointer type: memory|postgres|unknown."""
    return _checkpointer_type


def get_checkpointer() -> BaseCheckpointSaver:
    """
    Get the global checkpointer instance.

    Returns:
        BaseCheckpointSaver: The initialized checkpointer.

    Raises:
        RuntimeError: If checkpointer hasn't been initialized.
    """
    if _checkpointer is None:
        raise RuntimeError("Checkpointer not initialized. Call init_checkpointer() first.")
    return _checkpointer