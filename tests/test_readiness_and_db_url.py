"""Tests for database URL normalization/redaction and readiness endpoint."""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


def test_normalize_neon_postgresql_url():
    from app.core.database import normalize_database_url, redact_database_url

    url = "postgresql://user:supersecret@ep-abc.neon.tech/db?sslmode=require&channel_binding=require"
    normalized, connect_args = normalize_database_url(url)

    assert normalized.startswith("postgresql+asyncpg://")
    assert "sslmode=" not in normalized
    assert "channel_binding=" not in normalized
    # password remains in the actual URL (used for connection) but must be redacted for logs
    assert "supersecret" in normalized
    assert connect_args["ssl"] is True
    assert connect_args["timeout"] == 15
    redacted = redact_database_url(url)
    assert "supersecret" not in redacted
    assert "user" not in redacted
    assert "sslmode" not in redacted
    assert redacted == "postgresql://ep-abc.neon.tech/db"


def test_normalize_neon_postgres_scheme_url():
    from app.core.database import normalize_database_url

    url = "postgres://user:supersecret@ep-abc.neon.tech/db?sslmode=require&channel_binding=require"
    normalized, connect_args = normalize_database_url(url)

    assert normalized.startswith("postgresql+asyncpg://user:supersecret@ep-abc.neon.tech/db")
    assert "sslmode=" not in normalized
    assert "channel_binding=" not in normalized
    assert connect_args["ssl"] is True


def test_normalize_localhost_url_unchanged_semantics():
    from app.core.database import normalize_database_url, redact_database_url

    url = "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent"
    normalized, connect_args = normalize_database_url(url)

    assert normalized == url
    assert connect_args == {}
    redacted = redact_database_url(url)
    assert "@" not in redacted
    assert redacted == "postgresql+asyncpg://localhost:5432/appointment_agent"


def _create_test_app():
    os.environ["ENVIRONMENT"] = "development"
    os.environ["USE_MEMORY_CHECKPOINTER"] = "1"
    from app.core.config import get_settings

    get_settings.cache_clear()
    import importlib
    import app.main as main_module

    importlib.reload(main_module)
    return main_module.app


@pytest.mark.asyncio
async def test_health_ready_200_with_seeded_doctors(async_client):
    # seed 3 providers
    from app.models.provider import Provider

    async with async_client._test_session_maker() as session:
        session.add_all(
            [
                Provider(id=1, name="Dr. A", specialization="Physio", email="a@example.com", is_active=True),
                Provider(id=2, name="Dr. B", specialization="Dentist", email="b@example.com", is_active=True),
                Provider(id=3, name="Dr. C", specialization="Skin", email="c@example.com", is_active=True),
            ]
        )
        await session.commit()

    resp = await async_client.get("/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert body["doctors"] == 3
    assert body["checkpointer"] in {"memory", "postgres", "unknown"}
    # no sensitive/internal details
    dumped = str(body).lower()
    assert "localhost" not in dumped
    assert "127.0.0.1" not in dumped
    assert "traceback" not in dumped
    assert "psycopg" not in dumped


@pytest.mark.asyncio
async def test_health_ready_503_when_no_doctors(async_client):
    resp = await async_client.get("/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready"
    assert body["database"] == "ok"
    assert body["doctors"] == 0


@pytest.mark.asyncio
async def test_health_ready_503_when_db_unreachable():
    app = _create_test_app()
    from app.main import readiness_check

    with patch("app.main.check_database_connection", new=AsyncMock(return_value=False)):
        # call directly to avoid any dependency on actual DB rows
        response = await readiness_check()

    assert response.status_code == 503
    body = response.body
    text = body.decode("utf-8").lower()
    assert '"database":"error"' in text.replace(" ", "")
    assert "localhost" not in text
    assert "127.0.0.1" not in text
    assert "traceback" not in text
    assert "connection refused" not in text
