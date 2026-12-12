"""Database connection and session management using async SQLAlchemy."""
import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import URL, make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.base import Base
from app.core.config import get_settings

# Import models to register them with Base.metadata
from app.models import appointment, otp, patient_session, provider, service, user, usage  # noqa: F401

logger = logging.getLogger(__name__)

settings = get_settings()

_LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db", "database"}


def _is_local_db_host(host: str | None) -> bool:
    """Return True for local/docker service hosts where SSL/query tweaks are not forced."""
    if not host:
        return True
    return host.lower() in _LOCAL_DB_HOSTS


def redact_database_url(url: str) -> str:
    """Return a log-safe form of a database URL: scheme, host, port and database only.

    The username, password and query string (which can also carry credentials)
    are dropped, e.g. "postgresql+asyncpg://ep-abc.neon.tech/db". Never log or
    print a database URL without passing it through this first.
    """
    try:
        parsed = make_url((url or "").strip())
    except Exception:
        return "<invalid-database-url>"
    if parsed.drivername.startswith("sqlite"):
        return f"{parsed.drivername}:///{parsed.database or ''}"
    # Rebuild from the safe parts only (URL.set(username=None) keeps the old value).
    safe = URL.create(
        drivername=parsed.drivername,
        host=parsed.host,
        port=parsed.port,
        database=parsed.database,
    )
    return safe.render_as_string(hide_password=True)


def normalize_database_url(url: str) -> tuple[str, dict[str, Any]]:
    """Normalize DATABASE_URL for asyncpg and return (url, connect_args).

    - Converts postgres:// or postgresql:// to postgresql+asyncpg://.
    - Strips sslmode/channel_binding query params (asyncpg uses connect_args.ssl).
    - Enables SSL for non-local hosts (e.g. Neon).
    """
    raw = (url or "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://") :]

    parts = urlsplit(raw)
    scheme = parts.scheme
    is_sqlite = scheme.startswith("sqlite")
    connect_args: dict[str, Any] = {}

    if is_sqlite:
        return raw, connect_args

    query_items = parse_qsl(parts.query, keep_blank_values=True)
    filtered = [
        (key, value)
        for key, value in query_items
        if key.lower() not in {"sslmode", "channel_binding"}
    ]
    normalized = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(filtered, doseq=True), parts.fragment)
    )

    host = parts.hostname
    if not _is_local_db_host(host):
        connect_args["ssl"] = True
        connect_args["timeout"] = 15

    return normalized, connect_args


NORMALIZED_DATABASE_URL, CONNECT_ARGS = normalize_database_url(settings.database_url)
REDACTED_DATABASE_URL = redact_database_url(NORMALIZED_DATABASE_URL)

# Create async engine with settings appropriate for the database type
is_sqlite = NORMALIZED_DATABASE_URL.startswith("sqlite")
is_remote_db = (not is_sqlite) and (not _is_local_db_host(urlsplit(NORMALIZED_DATABASE_URL).hostname))

engine_kwargs: dict[str, Any] = {
    "echo": settings.database_echo,
    "pool_pre_ping": True,
}
if not is_sqlite:
    if is_remote_db:
        # Hosted Postgres (e.g. Neon): small pool, recycle idle connections.
        engine_kwargs["pool_size"] = 3
        engine_kwargs["max_overflow"] = 2
        engine_kwargs["pool_recycle"] = 300
    else:
        engine_kwargs["pool_size"] = settings.database_pool_size
        engine_kwargs["max_overflow"] = settings.database_max_overflow
    if CONNECT_ARGS:
        engine_kwargs["connect_args"] = CONNECT_ARGS

engine = create_async_engine(
    NORMALIZED_DATABASE_URL,
    **engine_kwargs,
)

# Create async session factory
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def init_db() -> None:
    """Initialize database connection and create tables.

    For remote/hosted databases, retries the first connection a few times because
    suspended databases (e.g. Neon) can take a few seconds to wake.
    """
    attempts = 3 if is_remote_db else 1
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            return
        except Exception as exc:
            last_error = exc
            if attempt >= attempts:
                break
            logger.warning(
                "Database connection attempt %s/%s failed (%s). Retrying in 2s. url=%s",
                attempt,
                attempts,
                type(exc).__name__,
                REDACTED_DATABASE_URL,
            )
            await asyncio.sleep(2)

    assert last_error is not None
    raise last_error


async def close_db() -> None:
    """Close database connection."""
    await engine.dispose()


async def check_database_connection(timeout_seconds: float = 3.0) -> bool:
    """Return True when the database answers `SELECT 1` within the timeout."""
    try:
        async with asyncio.timeout(timeout_seconds):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database readiness check failed: %s", type(exc).__name__)
        return False


@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Get async database session."""
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency for database session."""
    async with get_db_session() as session:
        yield session