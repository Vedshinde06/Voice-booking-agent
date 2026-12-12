#!/usr/bin/env python
"""
Reset and seed script for development database.

Drops all tables, recreates them from models, and inserts seed data.
Run with: python -m scripts.reset_and_seed --yes
"""
import argparse
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base import Base
from app.core.config import get_settings
from app.core.database import async_session_maker, engine, redact_database_url
from app.models.user import User
from app.models.provider import Provider
from app.models.service import Service
from app.models.appointment import Appointment

IST = ZoneInfo("Asia/Kolkata")


async def reset_database() -> None:
    """Drop all tables and recreate them."""
    print("Dropping all tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    print("Creating all tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    print("Database reset complete.")


async def seed_data(db: AsyncSession) -> None:
    """Insert seed data: 3 providers, each with 1 service."""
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


async def verify_seed(db: AsyncSession) -> None:
    """Verify the seed data was inserted correctly."""
    from sqlalchemy import select

    providers = (await db.execute(select(Provider).order_by(Provider.id))).scalars().all()
    services = (await db.execute(select(Service).order_by(Service.id))).scalars().all()

    print("\nVerification:")
    print(f"  Providers: {len(providers)}")
    for p in providers:
        svcs = [s for s in services if s.provider_id == p.id]
        print(f"    - {p.name} ({p.specialization}): {len(svcs)} service(s)")
        for s in svcs:
            print(f"      * {s.name} ({s.duration_minutes} min, Rs.{s.price})")

    assert len(providers) == 3, f"Expected 3 providers, got {len(providers)}"
    assert len(services) == 3, f"Expected 3 services, got {len(services)}"
    for p in providers:
        svcs = [s for s in services if s.provider_id == p.id]
        assert len(svcs) == 1, f"Provider {p.id} should have 1 service, has {len(svcs)}"

    print("\n[OK] All verifications passed!")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Reset and seed development database")
    parser.add_argument(
        "--yes",
        action="store_true",
        required=True,
        help="Confirm you want to wipe the database (required)",
    )
    parser.add_argument(
        "--i-know-this-wipes-production",
        action="store_true",
        help="Explicit flag to allow running in production",
    )
    args = parser.parse_args()

    if not args.yes:
        print("ERROR: This script will DELETE ALL DATA. Pass --yes to confirm.")
        sys.exit(1)

    settings = get_settings()

    # Refuse to run in production without explicit flag
    if settings.environment == "production" and not args.i_know_this_wipes_production:
        print("ERROR: This script will DELETE ALL DATA in production.")
        print("Pass --i-know-this-wipes-production to confirm.")
        sys.exit(1)

    if settings.environment == "production":
        print("WARNING: Running in production mode with explicit flag!")

    print(f"Database: {redact_database_url(settings.database_url)}")
    print(f"Debug mode: {settings.debug}")

    await reset_database()

    async with async_session_maker() as db:
        await seed_data(db)
        await verify_seed(db)

    await engine.dispose()
    print("\nDone!")


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())