"""
Checkpointer for LangGraph conversation persistence.

Provides both PostgreSQL (production) and in-memory (development) options.
"""
import os
from contextlib import AsyncExitStack
from typing import Any, Optional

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
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# Global checkpointer instance and its context manager
_checkpointer: Optional[BaseCheckpointSaver] = None
_checkpointer_cm: Optional[AsyncExitStack] = None


async def init_checkpointer() -> BaseCheckpointSaver:
    """
    Initialize the global checkpointer instance.

    Uses PostgreSQL in production, in-memory for development/testing.
    """
    global _checkpointer, _checkpointer_cm
    settings = get_settings()

    # Use in-memory checkpointer for development (Windows compatibility)
    # or when explicitly requested via environment variable
    use_memory = (
        os.environ.get("USE_MEMORY_CHECKPOINTER", "").lower() in ("1", "true", "yes")
        or os.name == "nt"  # Windows
        or not POSTGRES_AVAILABLE  # Fallback if postgres not installed
    )

    if use_memory:
        logger.info("Using in-memory checkpointer (development mode)")
        _checkpointer = MemorySaver()
        return _checkpointer

    # Production: PostgreSQL checkpointer
    logger.info("Using PostgreSQL checkpointer (production mode)")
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
    elif _checkpointer is not None:
        # MemorySaver doesn't need explicit closing
        _checkpointer = None
        logger.info("In-memory checkpointer closed")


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