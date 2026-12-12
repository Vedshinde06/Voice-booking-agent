#!/usr/bin/env python
"""
One-off: rename the three seeded doctors on an existing database.

    Dr. Sneha Shinde   -> Dr. Priya Shah  (id 1, Physiotherapy)
    Dr. Rahul Patil    -> Dr. Ravi Kumar  (id 2, Dentist)
    Dr. Atharva Jadhav -> Dr. Maya Singh  (id 3, Skin Specialist)

Only provider names change. Ids, specialties, emails, services, schedules and
appointments are untouched.

Safety:
- Reads the database URL from the DATABASE_URL environment variable only
  (no .env file) and never prints it.
- Refuses to run without --confirm.
- Idempotent: a provider already carrying its new name is left alone.
- A row is renamed only if its id, specialty AND old name all match;
  anything unexpected is reported and skipped.
- All updates happen in one transaction.

Usage:
    python -m scripts.rename_doctors --confirm
"""
import argparse
import asyncio
import os
import sys
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine


@dataclass(frozen=True)
class Rename:
    provider_id: int
    specialization: str
    old_name: str
    new_name: str


RENAMES: tuple[Rename, ...] = (
    Rename(1, "Physiotherapy", "Dr. Sneha Shinde", "Dr. Priya Shah"),
    Rename(2, "Dentist", "Dr. Rahul Patil", "Dr. Ravi Kumar"),
    Rename(3, "Skin Specialist", "Dr. Atharva Jadhav", "Dr. Maya Singh"),
)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db", "database"}


def _engine_args(url: str) -> tuple[str, dict[str, Any]]:
    """Make DATABASE_URL usable by asyncpg (same rules as app.core.database)."""
    raw = url.strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://"):]
    parts = urlsplit(raw)
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in {"sslmode", "channel_binding"}
    ]
    normalized = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment)
    )
    connect_args: dict[str, Any] = {}
    if (parts.hostname or "").lower() not in _LOCAL_HOSTS:
        connect_args = {"ssl": True, "timeout": 15}
    return normalized, connect_args


async def rename_doctors(conn: AsyncConnection) -> list[str]:
    """Apply the renames on an open connection. Returns one report line per provider.

    The caller owns the transaction (commit/rollback).
    """
    report: list[str] = []
    for r in RENAMES:
        row = (
            await conn.execute(
                text("SELECT name, specialization FROM providers WHERE id = :id"),
                {"id": r.provider_id},
            )
        ).first()

        if row is None:
            report.append(f"provider {r.provider_id}: not found, skipped")
            continue

        name, specialization = row
        if specialization != r.specialization:
            report.append(
                f"provider {r.provider_id}: specialty is '{specialization}', "
                f"expected '{r.specialization}', skipped"
            )
            continue
        if name == r.new_name:
            report.append(f"provider {r.provider_id}: already '{r.new_name}', no change")
            continue
        if name != r.old_name:
            report.append(
                f"provider {r.provider_id}: unexpected name '{name}', skipped"
            )
            continue

        result = await conn.execute(
            text(
                "UPDATE providers SET name = :new "
                "WHERE id = :id AND name = :old AND specialization = :spec"
            ),
            {"new": r.new_name, "id": r.provider_id, "old": r.old_name, "spec": r.specialization},
        )
        if result.rowcount == 1:
            report.append(f"provider {r.provider_id}: '{r.old_name}' -> '{r.new_name}'")
        else:
            report.append(f"provider {r.provider_id}: changed concurrently, skipped")
    return report


async def _run() -> int:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("ERROR: DATABASE_URL is not set in the environment.")
        return 1

    db_url, connect_args = _engine_args(url)
    engine = create_async_engine(db_url, connect_args=connect_args)
    try:
        async with engine.begin() as conn:
            report = await rename_doctors(conn)
    except Exception as exc:  # report the type only; messages can echo the DSN
        print(f"ERROR: rename failed ({type(exc).__name__}). No changes were committed.")
        return 1
    finally:
        await engine.dispose()

    for line in report:
        print(line)
    changed = sum(1 for line in report if "->" in line)
    print(f"Done: {changed} provider(s) renamed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rename the three seeded doctors.")
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Required. Actually connect and apply the rename.",
    )
    args = parser.parse_args(argv)
    if not args.confirm:
        print("Refusing to run without --confirm. Nothing was changed.")
        return 2
    return asyncio.run(_run())


if __name__ == "__main__":
    sys.exit(main())
