"""Usage counter service for rate limiting."""
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.usage import UsageCounter
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")


def _today_ist() -> datetime:
    """Get current date in IST timezone."""
    return datetime.now(IST).date()


async def consume(db: AsyncSession, kind: str, cap: int) -> bool:
    """
    Atomically increment and check a usage counter.

    Args:
        db: Database session
        kind: Counter kind (e.g., "chat_turn", "voice_turn", "voice_session", "session:abc123")
        cap: Maximum allowed count

    Returns:
        True if the increment succeeded (count was under cap), False otherwise.
    """
    # In development, always allow (but still track for testing)
    settings = get_settings()
    is_prod = settings.environment == "production"

    today = _today_ist()

    try:
        # Step 1: Upsert - insert row if not exists
        # Use PostgreSQL-specific ON CONFLICT DO NOTHING
        stmt = pg_insert(UsageCounter).values(day=today, kind=kind, count=0)
        stmt = stmt.on_conflict_do_nothing(index_elements=["day", "kind"])
        await db.execute(stmt)

        # Step 2: Atomic increment with cap check
        # Use UPDATE with WHERE count < cap, then check rowcount
        stmt = (
            update(UsageCounter)
            .where(UsageCounter.day == today)
            .where(UsageCounter.kind == kind)
            .where(UsageCounter.count < cap)
            .values(count=UsageCounter.count + 1)
        )
        result = await db.execute(stmt)
        await db.commit()

        # rowcount > 0 means a row was updated (increment succeeded)
        return result.rowcount > 0

    except SQLAlchemyError as e:
        await db.rollback()
        logger.warning("Usage counter DB error for kind=%s: %s", kind, e)
        if is_prod:
            return False
        return True
    except Exception as e:
        await db.rollback()
        logger.warning("Usage counter unexpected error for kind=%s: %s", kind, e)
        if is_prod:
            return False
        return True