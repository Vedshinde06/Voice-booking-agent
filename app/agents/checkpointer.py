"""
Checkpointer for LangGraph conversation persistence.

Provides both PostgreSQL (production) and in-memory (development) options.
"""
import asyncio
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.base import BaseCheckpointSaver

# Optional import for PostgreSQL checkpointer
try:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool
    POSTGRES_AVAILABLE = True
except ImportError:
    AsyncPostgresSaver = None
    AsyncConnectionPool = None
    dict_row = None
    POSTGRES_AVAILABLE = False

from app.core.config import get_settings
from app.core.database import redact_database_url
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# Global checkpointer instance and the connection pool behind it
_checkpointer: Optional[BaseCheckpointSaver] = None
_checkpointer_pool: Optional["AsyncConnectionPool"] = None
_checkpointer_type: str = "unknown"  # "memory" | "postgres" | "unknown"

# Pool settings. Neon closes idle connections, so each connection is checked when
# it is handed out and replaced after a short idle time or lifetime.
POOL_MIN_SIZE = 1
POOL_MAX_SIZE = 3
POOL_OPEN_TIMEOUT_SECONDS = 30.0
POOL_MAX_IDLE_SECONDS = 120.0
POOL_MAX_LIFETIME_SECONDS = 600.0

# Thread id read by the readiness probe. Never written to.
READINESS_PROBE_THREAD_ID = "__readiness_probe__"

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db", "database"}
_KEEPALIVE_PARAMS = (
    ("keepalives", "1"),
    ("keepalives_idle", "30"),
    ("keepalives_interval", "10"),
    ("keepalives_count", "3"),
)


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
    - Adds TCP keepalives for non-local hosts (unless already set).
    """
    raw = (database_url or "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    if raw.startswith("postgresql+asyncpg://"):
        raw = "postgresql://" + raw[len("postgresql+asyncpg://") :]

    parts = urlsplit(raw)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() != "channel_binding"]
    host = (parts.hostname or "").lower()
    if host not in _LOCAL_HOSTS:
        present = {k.lower() for k, _ in query}
        if "sslmode" not in present:
            query.append(("sslmode", "require"))
        for key, value in _KEEPALIVE_PARAMS:
            if key not in present:
                query.append((key, value))

    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment))


def _build_pool(db_uri: str) -> "AsyncConnectionPool":
    """Create (unopened) connection pool with the settings AsyncPostgresSaver requires."""
    return AsyncConnectionPool(
        conninfo=db_uri,
        min_size=POOL_MIN_SIZE,
        max_size=POOL_MAX_SIZE,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        check=AsyncConnectionPool.check_connection,
        max_idle=POOL_MAX_IDLE_SECONDS,
        max_lifetime=POOL_MAX_LIFETIME_SECONDS,
        name="checkpointer",
    )


async def init_checkpointer() -> BaseCheckpointSaver:
    """
    Initialize the global checkpointer instance.

    Production: requires PostgreSQL checkpointer and fails startup on errors.
    Development: uses in-memory when configured; if Postgres is configured but fails,
    logs an error and falls back to in-memory.
    """
    global _checkpointer, _checkpointer_pool, _checkpointer_type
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

    pool = None
    try:
        pool = _build_pool(db_uri)
        await pool.open(wait=True, timeout=POOL_OPEN_TIMEOUT_SECONDS)
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()
        _checkpointer_pool = pool
        _checkpointer = checkpointer
        _checkpointer_type = "postgres"
        logger.info("PostgreSQL checkpointer initialized")
        return _checkpointer
    except Exception as exc:
        if pool is not None:
            try:
                await pool.close()
            except Exception:
                pass
        # Never leak credentials; log type + redacted URL only.
        message = (
            f"Failed to initialize PostgreSQL checkpointer ({type(exc).__name__}) for {redacted}. "
            "Check DATABASE_URL and database availability."
        )
        if settings.is_production():
            raise RuntimeError(message) from exc
        logger.error("%s Falling back to in-memory checkpointer (development only).", message)
        _checkpointer = MemorySaver()
        _checkpointer_pool = None
        _checkpointer_type = "memory"
        return _checkpointer


async def close_checkpointer() -> None:
    """Close the global checkpointer connection pool."""
    global _checkpointer, _checkpointer_pool, _checkpointer_type
    if _checkpointer_pool is not None:
        await _checkpointer_pool.close()
        _checkpointer_pool = None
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


async def probe_checkpointer(timeout_seconds: float = 3.0) -> bool:
    """Read a fixed dummy thread from the checkpointer. True if the read succeeds.

    Never raises; errors are logged by type only (no hostnames, URLs or messages).
    """
    if _checkpointer is None:
        return False
    config = {"configurable": {"thread_id": READINESS_PROBE_THREAD_ID, "checkpoint_ns": ""}}
    try:
        await asyncio.wait_for(_checkpointer.aget_tuple(config), timeout=timeout_seconds)
        return True
    except Exception as exc:
        logger.warning("Readiness checkpointer probe failed: %s", type(exc).__name__)
        return False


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