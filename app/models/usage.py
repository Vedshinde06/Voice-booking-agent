"""Usage counter model for rate limiting."""
from datetime import date
from sqlalchemy import Integer, PrimaryKeyConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import Base


class UsageCounter(Base):
    """Daily usage counter per kind."""
    __tablename__ = "usage_counters"

    day: Mapped[date] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(120), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Explicit composite primary key
    __table_args__ = (
        PrimaryKeyConstraint("day", "kind", name="pk_usage_counters"),
    )