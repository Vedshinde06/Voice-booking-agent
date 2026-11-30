"""
PostgreSQL checkpointer for LangGraph conversation persistence.

Provides a globally managed AsyncPostgresSaver for the application lifetime.
"""
from contextlib import AsyncExitStack
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.config import get_settings
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# Global checkpointer instance and its context manager
_checkpointer: AsyncPostgresSaver | None = None
_checkpointer_cm: AsyncExitStack | None = None


async def init_checkpointer() -> AsyncPostgresSaver:
    """
    Initialize the global checkpointer instance.

    Creates the AsyncPostgresSaver using an async context manager,
    sets up the database tables, and stores it globally for the application lifetime.

    Returns:
        AsyncPostgresSaver: The initialized checkpointer.
    """
    global _checkpointer, _checkpointer_cm
    settings = get_settings()
    # Convert asyncpg URL to psycopg URL (remove +asyncpg)
    db_uri = settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
    
    # Create an AsyncExitStack to manage the context manager lifetime
    _checkpointer_cm = AsyncExitStack()
    _checkpointer = await _checkpointer_cm.enter_async_context(
        AsyncPostgresSaver.from_conn_string(db_uri)
    )
    await _checkpointer.setup()
    logger.info("PostgreSQL checkpointer initialized")
    return _checkpointer


async def close_checkpointer() -> None:
    """Close the global checkpointer connection pool."""
    global _checkpointer, _checkpointer_cm
    if _checkpointer_cm is not None:
        await _checkpointer_cm.aclose()
        _checkpointer_cm = None
        _checkpointer = None
        logger.info("PostgreSQL checkpointer closed")


def get_checkpointer() -> AsyncPostgresSaver:
    """
    Get the global checkpointer instance.

    Returns:
        AsyncPostgresSaver: The initialized checkpointer.

    Raises:
        RuntimeError: If checkpointer hasn't been initialized.
    """
    if _checkpointer is None:
        raise RuntimeError("Checkpointer not initialized. Call init_checkpointer() first.")
    return _checkpointer