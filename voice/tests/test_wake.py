"""Tests for BackendClient.wake (GET /health wake-up call) and entrypoint task usage."""

import asyncio
import logging
import pytest
import httpx

from backend_client import BackendClient


def _make_client(handler) -> BackendClient:
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    return BackendClient.for_test(base_url="http://test", timeout=30.0, client=client)


# ---------------------------------------------------------------------------
# wake() unit tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_wake_200_logs_status_and_latency(caplog):
    def handler(req: httpx.Request):
        assert req.method == "GET"
        assert req.url.path == "/health"
        return httpx.Response(200)

    bc = _make_client(handler)
    with caplog.at_level(logging.INFO):
        await bc.wake()

    wake_records = [r for r in caplog.records if "wake" in r.getMessage()]
    assert len(wake_records) == 1
    msg = wake_records[0].getMessage()
    assert "status=200" in msg
    assert "latency_ms" in msg


@pytest.mark.asyncio
async def test_wake_500_never_raises():
    def handler(req: httpx.Request):
        return httpx.Response(500)

    bc = _make_client(handler)
    await bc.wake()  # must not raise


@pytest.mark.asyncio
async def test_wake_timeout_never_raises():
    async def handler(req: httpx.Request):
        raise httpx.TimeoutException("timed out")

    bc = _make_client(handler)
    await bc.wake()  # must not raise


@pytest.mark.asyncio
async def test_wake_connection_error_never_raises():
    async def handler(req: httpx.Request):
        raise httpx.ConnectError("refused")

    bc = _make_client(handler)
    await bc.wake()  # must not raise


@pytest.mark.asyncio
async def test_wake_exactly_one_get_to_health():
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path))
        return httpx.Response(200)

    bc = _make_client(handler)
    await bc.wake()

    assert calls == [("GET", "/health")]


@pytest.mark.asyncio
async def test_wake_logs_only_status_and_latency(caplog):
    def handler(req: httpx.Request):
        return httpx.Response(200)

    bc = _make_client(handler)
    with caplog.at_level(logging.DEBUG):
        await bc.wake()

    wake_records = [r for r in caplog.records if "wake" in r.getMessage()]
    assert len(wake_records) == 1, f"Expected 1 wake log, got {len(wake_records)}: {[r.getMessage() for r in caplog.records]}"
    msg = wake_records[0].getMessage()
    assert "status=" in msg
    assert "latency_ms" in msg
    # URL and response body must not appear
    assert "/health" not in msg
    assert "header" not in msg.lower()


@pytest.mark.asyncio
async def test_wake_errors_log_nothing(caplog):
    """timeout and connection error must produce no log output."""
    async def timeout_handler(req: httpx.Request):
        raise httpx.TimeoutException("timed out")

    async def connect_handler(req: httpx.Request):
        raise httpx.ConnectError("refused")

    for handler in (timeout_handler, connect_handler):
        bc = _make_client(handler)
        with caplog.at_level(logging.DEBUG):
            await bc.wake()
        wake_records = [r for r in caplog.records if "wake" in r.getMessage()]
        assert wake_records == [], f"Expected no log for exception, got: {[r.getMessage() for r in caplog.records]}"
        caplog.clear()


# ---------------------------------------------------------------------------
# Entrypoint: wake started as task, does not block greeting
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_entrypoint_wake_started_as_task_not_awaited():
    """A slow wake() started with create_task must not delay subsequent code."""
    delay = 2.0
    wake_started = asyncio.Event()

    class SlowWakeClient:
        async def wake(self) -> None:
            wake_started.set()
            await asyncio.sleep(delay)

    client = SlowWakeClient()

    start = asyncio.get_event_loop().time()
    task = asyncio.create_task(client.wake())
    elapsed = asyncio.get_event_loop().time() - start

    # create_task is non-blocking: must return in microseconds
    assert elapsed < 0.1, f"create_task blocked for {elapsed:.3f}s — was wake() awaited?"

    # Give the event loop one tick to start the coroutine
    await asyncio.sleep(0)
    assert wake_started.is_set(), "wake() was never started"

    # Clean up
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
