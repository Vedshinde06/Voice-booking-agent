"""Key-fingerprint diagnostics in the voice worker. No network: httpx.MockTransport only."""

import logging
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from backend_client import BackendClient, ERROR_TEXT
from fingerprint import fingerprint

KEY = "worker-test-key-123"


def test_fingerprint_equal_strings_match():
    assert fingerprint(KEY) == fingerprint("worker-test-key-" + "123")


def test_fingerprint_different_strings_differ():
    assert fingerprint(KEY) != fingerprint(KEY + "x")
    assert fingerprint("abc") != fingerprint("abd")


def test_fingerprint_never_contains_input():
    for value in (KEY, "secret-value", "zz-not-hex-qq"):
        fp = fingerprint(value)
        assert value not in fp
        assert fp.startswith(f"len={len(value)} sha8=")
        assert len(fp.split("sha8=")[1]) == 8


def test_fingerprint_absent():
    assert fingerprint("") == "len=0 absent"
    assert fingerprint(None) == "len=0 absent"


@pytest.mark.asyncio
async def test_backend_401_logs_key_fingerprint(caplog):
    transport = httpx.MockTransport(lambda req: httpx.Response(401, json={"detail": "nope"}))
    client = BackendClient.for_test(
        base_url="http://test", timeout=5.0,
        client=httpx.AsyncClient(transport=transport), internal_api_key=KEY,
    )
    with caplog.at_level(logging.DEBUG):
        result = await client.chat("hello", "session-1")

    assert result == ERROR_TEXT
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [f"backend 401: key sent {fingerprint(KEY)}"]
    assert all(KEY not in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_backend_401_with_no_key_logs_absent(caplog):
    transport = httpx.MockTransport(lambda req: httpx.Response(401))
    client = BackendClient.for_test(
        base_url="http://test", timeout=5.0, client=httpx.AsyncClient(transport=transport),
    )
    with caplog.at_level(logging.WARNING):
        await client.chat("hello", "session-1")
    assert [r.getMessage() for r in caplog.records] == ["backend 401: key sent len=0 absent"]


@pytest.mark.asyncio
async def test_entrypoint_logs_key_fingerprint_at_start(caplog):
    """The fingerprint is logged before anything else; stop the job right after it."""
    import voice.agent as agent_module

    class _Stop(Exception):
        pass

    def _stop(*args, **kwargs):
        raise _Stop()

    fn = getattr(agent_module.entrypoint, "__wrapped__", agent_module.entrypoint)
    # Replace the settings object rather than mutating it (it is frozen, and its repr holds real config)
    fake_settings = SimpleNamespace(internal_api_key=KEY, backend_base_url="http://test", backend_timeout_seconds=5.0)
    with patch.object(agent_module, "settings", fake_settings), \
         patch.object(agent_module, "BackendClient", side_effect=_stop), \
         caplog.at_level(logging.INFO):
        with pytest.raises(_Stop):
            await fn(object())

    messages = [r.getMessage() for r in caplog.records]
    assert f"worker internal key: {fingerprint(KEY)}" in messages
    assert all(KEY not in m for m in messages)
