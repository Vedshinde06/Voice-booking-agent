#!/usr/bin/env python
"""
Connectivity/readiness check for a Postgres database (local or hosted).

Usage:
  python scripts/check_prod_db.py
  python scripts/check_prod_db.py --seed

Safety:
- Refuses remote hosts unless --allow-remote is passed.
- Never prints passwords or raw DB error strings.
- --seed only calls the existing seed_if_empty logic (no wipe).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

# Ensure project root is importable when run as a script.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.agents.checkpointer import get_checkpointer_database_url
from app.core.database import normalize_database_url, redact_database_url
from scripts.seed_if_empty import ensure_tables_exist, seed_data


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db", "database"}
REQUIRED_TABLES = [
    "providers",
    "services",
    "users",
    "appointments",
    "otp_challenges",
    "patient_sessions",
]


def _is_local_host(host: str | None) -> bool:
    return (host or "").lower() in LOCAL_HOSTS


def _print_result(name: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    suffix = f" - {detail}" if detail else ""
    print(f"[{status}] {name}{suffix}")


async def _count_table(conn, table: str) -> int:
    # table names are from a fixed allowlist
    result = await conn.execute(text(f'SELECT COUNT(*) FROM "{table}"'))
    return int(result.scalar_one() or 0)


async def _check_checkpointer(db_url: str) -> tuple[bool, str]:
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    except Exception as exc:
        return False, f"import unavailable ({type(exc).__name__})"

    checkpointer_url = get_checkpointer_database_url(db_url)
    # Use autocommit connection for setup (creates tables/indexes).
    try:
        async with AsyncPostgresSaver.from_conn_string(checkpointer_url) as saver:
            await saver.setup()
            config = {"configurable": {"thread_id": "__prod_db_check__", "checkpoint_ns": ""}}
            checkpoint = {
                "v": 1,
                "id": "00000000-0000-0000-0000-000000000001",
                "ts": "2026-01-01T00:00:00+00:00",
                "channel_values": {"__probe__": True},
                "channel_versions": {"__probe__": "00000000-0000-0000-0000-000000000001"},
                "versions_seen": {},
                "pending_sends": [],
            }
            metadata = {"source": "check_prod_db", "step": -1, "writes": None, "parents": {}}
            await saver.aput(config, checkpoint, metadata, {"__probe__": "00000000-0000-0000-0000-000000000001"})
            loaded = await saver.aget_tuple(config)
            await saver.adelete_thread("__prod_db_check__")
            if loaded is None or not loaded.checkpoint:
                return False, "checkpoint write/read failed"
            return True, "setup + write/read/delete ok"
    except Exception as exc:
        return False, f"error ({type(exc).__name__})"


async def main() -> int:
    parser = argparse.ArgumentParser(description="Check connectivity to the configured Postgres database.")
    parser.add_argument("--seed", action="store_true", help="Run seed_if_empty after checks (no wipe).")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow non-local hosts (required for Neon/hosted DBs).",
    )
    args = parser.parse_args()

    raw_url = os.environ.get("DATABASE_URL", "")
    if not raw_url:
        print("[FAIL] DATABASE_URL - missing")
        return 1

    normalized_url, connect_args = normalize_database_url(raw_url)
    redacted = redact_database_url(normalized_url)
    host = urlsplit(normalized_url).hostname
    print(f"Database URL (redacted): {redacted}")
    print(f"Host: {host or '<unknown>'}")

    if not _is_local_host(host) and not args.allow_remote:
        _print_result("remote host guard", False, "remote host refused (pass --allow-remote to override)")
        return 2

    engine = create_async_engine(
        normalized_url,
        echo=False,
        pool_pre_ping=True,
        poolclass=NullPool,
        connect_args=connect_args,
    )

    overall_ok = True
    try:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            _print_result("select 1", True)
        except Exception as exc:
            _print_result("select 1", False, type(exc).__name__)
            return 1

        # Ensure tables exist (safe, no wipe) so the script can report table presence.
        try:
            await ensure_tables_exist()
            _print_result("ensure tables exist", True)
        except Exception as exc:
            _print_result("ensure tables exist", False, type(exc).__name__)
            overall_ok = False

        async with engine.connect() as conn:
            # list tables
            try:
                result = await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' ORDER BY table_name"
                    )
                )
                tables = [row[0] for row in result.fetchall()]
                _print_result("list tables", True, f"{len(tables)} tables")
                for name in tables:
                    print(f"  - {name}")
            except Exception as exc:
                _print_result("list tables", False, type(exc).__name__)
                tables = []
                overall_ok = False

            for required in REQUIRED_TABLES:
                exists = required in tables
                _print_result(f"table {required}", exists)
                if not exists:
                    overall_ok = False

            for table in ["providers", "services", "users", "appointments"]:
                if table in tables:
                    try:
                        count = await _count_table(conn, table)
                        _print_result(f"count {table}", True, str(count))
                    except Exception as exc:
                        _print_result(f"count {table}", False, type(exc).__name__)
                        overall_ok = False
                else:
                    _print_result(f"count {table}", False, "missing table")

        # Checkpointer check (uses psycopg URL / langgraph saver)
        cp_ok, cp_detail = await _check_checkpointer(normalized_url)
        _print_result("checkpointer setup/write/read/delete", cp_ok, cp_detail)
        if not cp_ok:
            overall_ok = False

        if args.seed:
            try:
                # seed_if_empty uses app engine/sessionmaker (same env)
                from app.core.database import async_session_maker, engine as app_engine

                async with async_session_maker() as session:
                    inserted = await seed_data(session)
                await app_engine.dispose()
                _print_result("seed_if_empty", True, "inserted" if inserted else "already present")
            except Exception as exc:
                _print_result("seed_if_empty", False, type(exc).__name__)
                overall_ok = False

    finally:
        await engine.dispose()

    print("OVERALL:", "PASS" if overall_ok else "FAIL")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    # psycopg async requires a selector-compatible loop on Windows.
    if sys.platform == "win32":
        try:
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        except Exception:
            pass
    raise SystemExit(asyncio.run(main()))
