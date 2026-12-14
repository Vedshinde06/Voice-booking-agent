"""Worker side of the model warmup: BackendClient.warmup() and the entrypoint wiring.

The warmup is fire-and-forget after wake(): a slow, hanging or failing warmup must
not delay session start, the greeting or the first user turn.
"""

import asyncio
import logging
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

sys.path.insert(0, 'F:\\Projects\\Booking_agent')

import voice.agent as agent_module
from voice.backend_client import WARMUP_TIMEOUT_SECONDS, BackendClient

KEY = "test-internal-key"


def _make_client(handler) -> BackendClient:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return BackendClient.for_test(base_url="http://test/", timeout=30.0, client=client, internal_api_key=KEY)


# ---------------------------------------------------------------------------
# BackendClient.warmup()
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_warmup_posts_once_with_key_and_short_timeout(caplog):
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, req.headers.get("X-Internal-Key"), req.extensions["timeout"]))
        return httpx.Response(202, json={"status": "accepted"})

    with caplog.at_level(logging.INFO):
        await _make_client(handler).warmup()

    assert len(seen) == 1
    method, path, key, timeout = seen[0]
    assert (method, path, key) == ("POST", "/agent/warmup", KEY)
    assert timeout["read"] == WARMUP_TIMEOUT_SECONDS <= 5.0
    # the worker's own log line (httpx's request logger is separate and holds no key)
    messages = [r.getMessage() for r in caplog.records if r.name == "voice.backend_client"]
    assert len(messages) == 1 and messages[0].startswith("warmup request: status=202 latency_ms=")
    assert KEY not in caplog.text
    assert "/agent/warmup" not in messages[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("exc", [httpx.TimeoutException("t"), httpx.ConnectError("c"), RuntimeError("x")])
async def test_warmup_never_raises_and_logs_nothing_on_error(exc, caplog):
    def handler(req):
        raise exc

    with caplog.at_level(logging.DEBUG):
        await _make_client(handler).warmup()
    assert [r for r in caplog.records if r.name == "voice.backend_client"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 500, 503])
async def test_warmup_non_202_never_raises(status):
    await _make_client(lambda req: httpx.Response(status)).warmup()


# ---------------------------------------------------------------------------
# start_backend_warmup / entrypoint
# ---------------------------------------------------------------------------

class FakeBackend:
    """wake() and warmup() with configurable delay/failure; records the order."""

    def __init__(self, warmup_delay=0.0, warmup_error=None, wake_delay=0.0):
        self.warmup_delay = warmup_delay
        self.warmup_error = warmup_error
        self.wake_delay = wake_delay
        self.events: list[str] = []
        self.warmup_started = asyncio.Event()

    async def wake(self):
        self.events.append("wake")
        await asyncio.sleep(self.wake_delay)

    async def warmup(self):
        self.events.append("warmup")
        self.warmup_started.set()
        if self.warmup_error is not None:
            raise self.warmup_error
        await asyncio.sleep(self.warmup_delay)


async def _drain_background():
    tasks = list(agent_module._background_tasks)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_start_backend_warmup_returns_at_once_and_runs_wake_then_warmup():
    backend = FakeBackend(warmup_delay=30.0)
    start = time.monotonic()
    task = agent_module.start_backend_warmup(backend)
    assert time.monotonic() - start < 0.05
    await asyncio.wait_for(backend.warmup_started.wait(), timeout=1.0)
    assert backend.events == ["wake", "warmup"]
    assert task in agent_module._background_tasks
    await _drain_background()


@pytest.mark.asyncio
async def test_failing_warmup_task_ends_cleanly():
    backend = FakeBackend(warmup_error=RuntimeError("boom"))
    task = agent_module.start_backend_warmup(backend)
    await asyncio.wait_for(task, timeout=1.0)
    assert task.exception() is None
    assert task not in agent_module._background_tasks  # reference released when done


class FakeSession:
    """Just enough AgentSession for the entrypoint: start, say (greeting), close."""

    instances: list["FakeSession"] = []

    def __init__(self, **kwargs):
        self.handlers = {}
        self.greeting_at = None
        FakeSession.instances.append(self)

    def on(self, name):
        def register(fn):
            self.handlers[name] = fn
            return fn
        return register

    async def start(self, agent, room):
        pass

    async def _say(self, text):
        self.greeting_at = time.monotonic()
        self.greeting = text
        self.handlers["close"]()  # end the call right after the greeting

    def say(self, text, **kwargs):
        return self._say(text)

    def shutdown(self, *args, **kwargs):
        pass


def _fake_settings():
    return SimpleNamespace(
        internal_api_key=KEY, backend_base_url="http://test", backend_timeout_seconds=5.0,
        stt_model="deepgram/nova-3", stt_language="en-IN", stt_extra_kwargs={},
        tts_model="inworld/inworld-tts-2", tts_voice="Ashley",
        user_away_timeout=8.0, endpointing_min_delay=0.5, endpointing_max_delay=2.0,
        idle_nudge_count=2, max_call_seconds=300.0,
    )


async def _run_entrypoint(backend):
    fn = getattr(agent_module.entrypoint, "__wrapped__", agent_module.entrypoint)
    fake_inference = SimpleNamespace(
        STT=lambda **k: object(), TTS=lambda **k: object(), TurnDetector=lambda **k: object(),
    )
    ctx = SimpleNamespace(
        room=SimpleNamespace(name="room-warmup-test"),
        shutdown=lambda **k: None,
        delete_room=AsyncMock(),
    )
    FakeSession.instances.clear()
    with (
        patch.object(agent_module, "settings", _fake_settings()),
        patch.object(agent_module, "BackendClient", return_value=backend),
        patch.object(agent_module, "AgentSession", FakeSession),
        patch.object(agent_module, "inference", fake_inference),
        patch.object(agent_module, "TurnHandlingOptions", lambda **k: k),
    ):
        start = time.monotonic()
        await asyncio.wait_for(fn(ctx), timeout=2.0)
    return FakeSession.instances[-1], start


@pytest.mark.asyncio
@pytest.mark.parametrize("backend_kwargs", [
    {"warmup_delay": 30.0},                    # hanging warmup
    {"warmup_error": RuntimeError("boom")},    # failing warmup
    {"wake_delay": 30.0},                      # sleeping host: warmup waits behind wake
])
async def test_slow_or_failing_warmup_does_not_delay_session_start(backend_kwargs):
    backend = FakeBackend(**backend_kwargs)
    try:
        session, start = await _run_entrypoint(backend)
        assert session.greeting == agent_module.GREETING_TEXT
        assert session.greeting_at - start < 0.5
        # the background task still runs after the greeting: wake first, then warmup
        for _ in range(5):
            await asyncio.sleep(0)
        assert backend.events[0] == "wake"
        if "wake_delay" not in backend_kwargs:
            await asyncio.wait_for(backend.warmup_started.wait(), timeout=1.0)
            assert backend.events == ["wake", "warmup"]
    finally:
        await _drain_background()
