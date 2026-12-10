"""The worker's backend client, built the way the entrypoint builds it, sends the internal key.

No network: every request goes through httpx.MockTransport.
"""

from types import SimpleNamespace

import httpx
import pytest

from voice.agent import build_backend_client

DUMMY_KEY = "dummy-internal-key-for-tests"


def _settings(internal_api_key: str) -> SimpleNamespace:
    # Stand-in for voice.config.Config; only the fields the client wiring reads.
    return SimpleNamespace(
        backend_base_url="http://backend.test",
        backend_timeout_seconds=5.0,
        internal_api_key=internal_api_key,
    )


@pytest.fixture
def captured(monkeypatch):
    """Route every httpx.AsyncClient through a MockTransport and record the requests."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"response": "ok"})

    real_async_client = httpx.AsyncClient

    def mock_async_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", mock_async_client)
    return requests


async def _send_one(internal_api_key: str, captured: list) -> httpx.Request:
    client = build_backend_client(_settings(internal_api_key))
    assert await client.chat("hello", "session-wiring") == "ok"
    assert len(captured) == 1
    assert captured[0].url.path == "/agent/chat"
    return captured[0]


@pytest.mark.asyncio
async def test_entrypoint_client_sends_configured_key(captured):
    request = await _send_one(DUMMY_KEY, captured)
    assert request.headers.get("X-Internal-Key") == DUMMY_KEY


@pytest.mark.asyncio
@pytest.mark.parametrize("unset", ["", "   ", "\n"])
async def test_entrypoint_client_sends_no_key_when_unset(captured, unset):
    request = await _send_one(unset, captured)
    assert "X-Internal-Key" not in request.headers


@pytest.mark.asyncio
async def test_entrypoint_client_strips_whitespace_from_key(captured):
    request = await _send_one(f"  {DUMMY_KEY}\n", captured)
    assert request.headers.get("X-Internal-Key") == DUMMY_KEY
