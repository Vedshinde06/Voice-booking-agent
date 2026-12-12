#!/usr/bin/env python
"""
Seed script for production database.

Creates missing tables and inserts the 3 providers plus 1 service each
(identical data and fixed ids 1 to 3) ONLY if the providers table is empty.
It never deletes anything and prints what it did.
"""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base import Base
from app.core.config import get_settings
from app.core.database import async_session_maker, engine, redact_database_url
from app.models.provider import Provider
from app.models.service import Service

IST = ZoneInfo("Asia/Kolkata")


async def ensure_tables_exist() -> None:
    """Create tables if they don't exist."""
    print("Ensuring database tables exist...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables ensured.")


async def seed_data(db: AsyncSession) -> bool:
    """
    Insert seed data: 3 providers, each with 1 service.
    Returns True if data was inserted, False if already existed.
    """
    # Check if providers table already has data
    result = await db.execute(select(Provider).limit(1))
    existing = result.scalars().first()

    if existing:
        print("Providers table not empty - skipping seed.")
        return False

    print("Seeding providers and services...")

    # Provider 1: Dr. Priya Shah - Physiotherapy
    provider1 = Provider(
        id=1,
        name="Dr. Priya Shah",
        specialization="Physiotherapy",
        email="sneha.shinde@example.com",
        is_active=True,
        created_at=datetime.now(IST),
    )

    # Provider 2: Dr. Ravi Kumar - Dentist
    provider2 = Provider(
        id=2,
        name="Dr. Ravi Kumar",
        specialization="Dentist",
        email="rahul.patil@example.com",
        is_active=True,
        created_at=datetime.now(IST),
    )

    # Provider 3: Dr. Maya Singh - Skin Specialist
    provider3 = Provider(
        id=3,
        name="Dr. Maya Singh",
        specialization="Skin Specialist",
        email="atharva.jadhav@example.com",
        is_active=True,
        created_at=datetime.now(IST),
    )

    db.add_all([provider1, provider2, provider3])
    await db.flush()

    # Services (30 minutes each, fixed IDs)
    service1 = Service(
        id=1,
        provider_id=1,
        name="Physiotherapy Session",
        duration_minutes=30,
        price=500.00,
    )

    service2 = Service(
        id=2,
        provider_id=2,
        name="Dental Consultation",
        duration_minutes=30,
        price=800.00,
    )

    service3 = Service(
        id=3,
        provider_id=3,
        name="Skin Consultation",
        duration_minutes=30,
        price=1000.00,
    )

    db.add_all([service1, service2, service3])
    await db.flush()
    await db.commit()

    print("Seed data inserted:")
    print("  Provider 1: Dr. Priya Shah (Physiotherapy) - Service 1: Physiotherapy Session (30 min, Rs.500)")
    print("  Provider 2: Dr. Ravi Kumar (Dentist) - Service 2: Dental Consultation (30 min, Rs.800)")
    print("  Provider 3: Dr. Maya Singh (Skin Specialist) - Service 3: Skin Consultation (30 min, Rs.1000)")

    return True


async def main() -> int:
    settings = get_settings()

    # Refuse to run in production without explicit flag
    if settings.environment == "production":
        if "--i-know-this-wipes-production" not in sys.argv:
            print("ERROR: This script will modify production database.")
            print("Pass --i-know-this-wipes-production to confirm.")
            return 1
        print("WARNING: Running seed in production mode with explicit flag!")

    print(f"Database: {redact_database_url(settings.database_url)}")
    print(f"Environment: {settings.environment}")

    await ensure_tables_exist()

    async with async_session_maker() as db:
        inserted = await seed_data(db)
        if inserted:
            print("\nDone!")
        else:
            print("\nNo changes made.")

    await engine.dispose()
    return 0


if __name__ == "__main__":
    import asyncio
    sys.exit(asyncio.run(main()))