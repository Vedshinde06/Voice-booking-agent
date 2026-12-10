"""Key-fingerprint diagnostics on the backend. No network and no database."""

import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.utils.fingerprint import fingerprint

EXPECTED = "backend-expected-key-456"
PROVIDED = "wrong-provided-key-789"


def test_fingerprint_equal_strings_match():
    assert fingerprint(EXPECTED) == fingerprint("backend-expected-key-" + "456")


def test_fingerprint_different_strings_differ():
    assert fingerprint(EXPECTED) != fingerprint(PROVIDED)
    assert fingerprint("abc") != fingerprint("abd")


def test_fingerprint_never_contains_input():
    for value in (EXPECTED, PROVIDED, "secret-value", "zz-not-hex-qq"):
        fp = fingerprint(value)
        assert value not in fp
        assert fp.startswith(f"len={len(value)} sha8=")


def test_fingerprint_absent():
    assert fingerprint("") == "len=0 absent"
    assert fingerprint(None) == "len=0 absent"


def _app():
    import sys
    import app.routers.agent  # noqa: F401  (app.routers re-exports the router as "agent")
    from app.core.database import get_db

    agent_module = sys.modules["app.routers.agent"]

    app = FastAPI()
    app.include_router(agent_module.router)

    async def no_db():
        yield None

    app.dependency_overrides[get_db] = no_db
    return app, agent_module


@pytest.mark.asyncio
@pytest.mark.parametrize("header,expected_provided", [
    ({"X-Internal-Key": PROVIDED}, fingerprint(PROVIDED)),
    ({}, "len=0 absent"),
])
async def test_rejected_voice_key_logs_both_fingerprints(caplog, header, expected_provided):
    app, agent_module = _app()
    fake = SimpleNamespace(environment="production", internal_api_key=EXPECTED)

    with patch.object(agent_module, "get_settings", return_value=fake), \
         caplog.at_level(logging.DEBUG):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/agent/chat",
                json={"message": "hello", "session_id": "session-fp-12345678", "channel": "voice"},
                headers=header,
            )

    assert resp.status_code == 401
    warnings = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings == [
        f"voice key rejected: provided {expected_provided} expected {fingerprint(EXPECTED)}"
    ]
    for r in caplog.records:
        assert EXPECTED not in r.getMessage()
        assert PROVIDED not in r.getMessage()
