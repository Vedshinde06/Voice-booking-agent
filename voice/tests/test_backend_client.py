"""Tests for backend_client.py using httpx.MockTransport."""

import pytest
import httpx
import json
from backend_client import BackendClient, BUSY_TEXT, ERROR_TEXT


def create_mock_transport(response_status: int, response_json: dict = None, response_text: str = ""):
    """Create a mock transport that returns the specified response."""
    def handler(request: httpx.Request):
        # Verify request body
        assert request.method == "POST"
        assert request.url.path == "/agent/chat"
        body = json.loads(request.content)
        assert body == {
            "message": "test message",
            "session_id": "test-session",
            "channel": "voice",
        }
        if response_json is not None:
            content = json.dumps(response_json).encode()
            return httpx.Response(
                status_code=response_status,
                content=content,
                headers={"content-type": "application/json"},
            )
        return httpx.Response(
            status_code=response_status,
            text=response_text,
        )
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_backend_client_200_with_text():
    transport = create_mock_transport(200, {"response": "Hello from backend"})
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == "Hello from backend"


@pytest.mark.asyncio
async def test_backend_client_200_empty_response():
    transport = create_mock_transport(200, {"response": ""})
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == ERROR_TEXT


@pytest.mark.asyncio
async def test_backend_client_200_missing_response_field():
    transport = create_mock_transport(200, {})
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == ERROR_TEXT


@pytest.mark.asyncio
async def test_backend_client_503():
    transport = create_mock_transport(503)
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == BUSY_TEXT


@pytest.mark.asyncio
async def test_backend_client_500():
    transport = create_mock_transport(500)
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == ERROR_TEXT


@pytest.mark.asyncio
async def test_backend_client_timeout():
    async def timeout_handler(request: httpx.Request):
        raise httpx.TimeoutException("Request timed out")

    transport = httpx.MockTransport(timeout_handler)
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == ERROR_TEXT


@pytest.mark.asyncio
async def test_backend_client_connection_error():
    async def connect_error_handler(request: httpx.Request):
        raise httpx.ConnectError("Connection failed")

    transport = httpx.MockTransport(connect_error_handler)
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    result = await client.chat("test message", "test-session")
    assert result == ERROR_TEXT


@pytest.mark.asyncio
async def test_backend_client_request_body():
    """Verify the exact request body sent."""
    captured = {}

    async def capture_handler(request: httpx.Request):
        captured["body"] = json.loads(request.content)
        content = json.dumps({"response": "ok"}).encode()
        return httpx.Response(200, content=content, headers={"content-type": "application/json"})

    transport = httpx.MockTransport(capture_handler)
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    await client.chat("hello world", "session-123")
    assert captured["body"] == {
        "message": "hello world",
        "session_id": "session-123",
        "channel": "voice",
    }


@pytest.mark.asyncio
async def test_backend_client_exactly_one_request():
    """Verify exactly one request per call."""
    call_count = 0

    async def count_handler(request: httpx.Request):
        nonlocal call_count
        call_count += 1
        return httpx.Response(200, json={"response": "ok"})

    transport = httpx.MockTransport(count_handler)
    test_client = httpx.AsyncClient(transport=transport)
    client = BackendClient.for_test(base_url="http://test", timeout=30.0, client=test_client)

    await client.chat("test", "session")
    assert call_count == 1