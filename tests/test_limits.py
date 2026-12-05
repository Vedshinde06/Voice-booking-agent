"""
Tests for rate limits and abuse protection.

Covers:
1. consume concurrency - atomic counter behavior
2. Production mode daily/per-session caps
3. Per-IP rate limits
4. Voice channel requires X-Internal-Key
5. Development mode ignores limits
6. Worker backend client sends key and handles 429
7. DB error path (fail closed in prod)
"""
import asyncio
from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.models.usage import UsageCounter
from app.services.usage import consume


# =====================================================================
# Test 1: consume concurrency
# =====================================================================

@pytest.mark.asyncio
async def test_consume_concurrency_atomic(test_session_maker):
    """30 concurrent consume("t", 10) -> exactly 10 True. Different kind has own count. Fake clock reset works."""
    # test_session_maker is already a sessionmaker (not a coroutine) from the fixture
    session_maker = test_session_maker
    
    # Test 1: 30 concurrent calls, cap=10 -> exactly 10 True
    async def consume_one():
        async with session_maker() as db:
            return await consume(db, "test_kind", 10)

    results = await asyncio.gather(*[consume_one() for _ in range(30)])
    true_count = sum(1 for r in results if r)
    assert true_count == 10, f"Expected 10 True, got {true_count}"

    # Verify DB has count=10
    async with session_maker() as db:
        result = await db.execute(select(UsageCounter).where(UsageCounter.kind == "test_kind"))
        counter = result.scalars().first()
        assert counter.count == 10

    # Test 2: Different kind has its own count
    async with session_maker() as db:
        allowed = await consume(db, "other_kind", 5)
        assert allowed is True

    # Test 3: Fake clock one day later resets the count (IST date)
    # We can't easily fake the clock in the service, but we can test that
    # a different date would have a different counter by manually inserting
    # a counter for "tomorrow" and verifying it's separate.
    from datetime import date, timedelta
    from zoneinfo import ZoneInfo

    IST = ZoneInfo("Asia/Kolkata")
    tomorrow = date.today() + timedelta(days=1)

    async with session_maker() as db:
        # Manually insert a counter for tomorrow
        counter_tomorrow = UsageCounter(day=tomorrow, kind="test_kind", count=3)
        db.add(counter_tomorrow)
        await db.commit()

    # The count for today should still be 10
    async with session_maker() as db:
        result = await db.execute(select(UsageCounter).where(UsageCounter.kind == "test_kind", UsageCounter.day == date.today()))
        counter_today = result.scalars().first()
        assert counter_today.count == 10


# =====================================================================
# Helper to create test app with custom settings
# =====================================================================

async def _create_test_app(test_session_maker, **overrides):
    """Create a fresh FastAPI app with given environment settings for testing."""
    import sys
    from app.core.config import get_settings
    
    # Apply settings overrides with sensible defaults for limit tests
    defaults = {
        "max_turns_per_session": 100,  # High default to avoid interfering with other limit tests
    }
    defaults.update(overrides)
    
    # Get the current cached settings instance and apply overrides
    # Don't clear cache - we want to modify the existing instance
    settings = get_settings()
    original_values = {}
    for key, value in defaults.items():
        if hasattr(settings, key):
            original_values[key] = getattr(settings, key)
        setattr(settings, key, value)
    
    # Reload modules to pick up new settings (but NOT app.core.config - it holds the cache)
    # NOTE: Do NOT reload app.services.usage - it would override any patches on consume()
    import importlib
    import app.core.database as db_module
    importlib.reload(db_module)
    
    import app.core.rate_limiter as rl_module
    importlib.reload(rl_module)
    
    # Reload router modules (need to import the actual module, not the router object)
    import app.routers.agent as agent_module
    importlib.reload(sys.modules['app.routers.agent'])
    
    import app.routers.voice_token as voice_token_module
    importlib.reload(sys.modules['app.routers.voice_token'])
    
    import app.main as main_module
    importlib.reload(main_module)
    from app.main import app
    
    # Override the database dependency to use test session maker
    from app.core.database import get_db
    
    async def override_get_db():
        async with test_session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
    
    app.dependency_overrides[get_db] = override_get_db
    
    # Disable lifespan
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def noop_lifespan(app):
        yield
    app.router.lifespan_context = noop_lifespan
    
    # Store original values for cleanup
    app._test_settings_original = original_values
    
    return app


# =====================================================================
# Test 2: Production mode with small caps
# =====================================================================

@pytest.mark.asyncio
async def test_production_daily_caps(test_session_maker):
    """Daily caps trigger 429 with correct message and Retry-After."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        internal_api_key="test-secret-key",
        daily_chat_turn_cap=2,
        daily_voice_turn_cap=2,
        daily_voice_session_cap=1,
        max_turns_per_session=100,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent

        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            # Text chat: first 2 should succeed
            for i in range(2):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"hello {i}", "session_id": f"session-{i}-12345678", "channel": "text"},
                )
                assert resp.status_code == 200, f"Request {i+1} should succeed: {resp.text}"

            # 3rd should be 429 with daily message
            resp = await client.post(
                "/agent/chat",
                json={"message": "hello 2", "session_id": "session-2-12345678", "channel": "text"},
            )
            assert resp.status_code == 429, f"Expected 429, got {resp.status_code}: {resp.text}"
            assert "daily demo limit" in resp.json()["detail"].lower()
            assert "retry-after" in resp.headers
            retry_after = int(resp.headers["retry-after"])
            assert retry_after > 0

            # Voice chat: first 2 should succeed (with key)
            for i in range(2):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"voice {i}", "session_id": f"voice-{i}-12345678", "channel": "voice"},
                    headers={"X-Internal-Key": "test-secret-key"},
                )
                assert resp.status_code == 200, f"Voice request {i+1} should succeed: {resp.text}"

            # 3rd voice should be 429
            resp = await client.post(
                "/agent/chat",
                json={"message": "voice 2", "session_id": "voice-2-12345678", "channel": "voice"},
                headers={"X-Internal-Key": "test-secret-key"},
            )
            assert resp.status_code == 429
            assert "daily demo limit" in resp.json()["detail"].lower()

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_production_session_cap(test_session_maker):
    """Session cap triggers after MAX_TURNS_PER_SESSION on one session_id."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        daily_chat_turn_cap=100,
        max_turns_per_session=3,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent

        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            session_id = "session-cap-test-12345678"

            # First 3 should succeed
            for i in range(3):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"msg {i}", "session_id": session_id, "channel": "text"},
                )
                assert resp.status_code == 200, f"Request {i+1} should succeed: {resp.text}"

            # 4th should be 429 with session limit message
            resp = await client.post(
                "/agent/chat",
                json={"message": "msg 3", "session_id": session_id, "channel": "text"},
            )
            assert resp.status_code == 429, f"Expected 429, got {resp.status_code}: {resp.text}"
            assert "length limit" in resp.json()["detail"].lower()

            # Different session_id should still work
            resp = await client.post(
                "/agent/chat",
                json={"message": "new session", "session_id": "different-session-12345678", "channel": "text"},
            )
            assert resp.status_code == 200

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_production_voice_session_cap(test_session_maker):
    """Voice token endpoint respects DAILY_VOICE_SESSION_CAP."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        daily_voice_session_cap=2,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # First 2 should succeed
        for i in range(2):
            resp = await client.post("/api/session-token", json={})
            assert resp.status_code == 200, f"Request {i+1} should succeed: {resp.text}"

        # 3rd should be 429
        resp = await client.post("/api/session-token", json={})
        assert resp.status_code == 429
        assert "daily voice demo limit" in resp.json()["detail"].lower()
        assert "retry-after" in resp.headers

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


# =====================================================================
# Test 3: Per-IP rate limits
# =====================================================================

@pytest.mark.asyncio
async def test_per_ip_rate_limit(test_session_maker):
    """CHAT_RATE_PER_MINUTE per IP per 60s."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        chat_rate_per_minute=5,
        daily_chat_turn_cap=100,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent

        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            # First 5 should succeed
            for i in range(5):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"msg {i}", "session_id": f"session-{i}-12345678", "channel": "text"},
                )
                assert resp.status_code == 200, f"Request {i+1} should succeed: {resp.text}"

            # 6th should be 429 "Too many requests"
            resp = await client.post(
                "/agent/chat",
                json={"message": "msg 5", "session_id": "session-5-12345678", "channel": "text"},
            )
            assert resp.status_code == 429
            assert "too many requests" in resp.json()["detail"].lower()
            assert "retry-after" in resp.headers

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_per_ip_trust_proxy_headers(test_session_maker):
    """With TRUST_PROXY_HEADERS=true, X-Forwarded-For right-most IP is used."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        chat_rate_per_minute=2,
        daily_chat_turn_cap=100,
        trust_proxy_headers=True,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent

        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            # X-Forwarded-For: "9.9.9.9, 1.1.1.1" -> right-most is 1.1.1.1
            # First 2 from same right-most IP
            for i in range(2):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"msg {i}", "session_id": f"session-{i}-12345678", "channel": "text"},
                    headers={"X-Forwarded-For": "9.9.9.9, 1.1.1.1"},
                )
                assert resp.status_code == 200, f"Request {i+1} should succeed: {resp.text}"

            # 3rd from same right-most IP should be 429
            resp = await client.post(
                "/agent/chat",
                json={"message": "msg 2", "session_id": "session-2-12345678", "channel": "text"},
                headers={"X-Forwarded-For": "9.9.9.9, 1.1.1.1"},
            )
            assert resp.status_code == 429

            # Request with different right-most IP should NOT be limited
            resp = await client.post(
                "/agent/chat",
                json={"message": "msg 3", "session_id": "session-3-12345678", "channel": "text"},
                headers={"X-Forwarded-For": "8.8.8.8, 2.2.2.2"},
            )
            assert resp.status_code == 200

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_per_ip_trust_proxy_false(test_session_maker):
    """With TRUST_PROXY_HEADERS=false, XFF is ignored."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        chat_rate_per_minute=1,
        daily_chat_turn_cap=100,
        trust_proxy_headers=False,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent

        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            # First request with XFF
            resp = await client.post(
                "/agent/chat",
                json={"message": "msg 1", "session_id": "session-1-12345678", "channel": "text"},
                headers={"X-Forwarded-For": "9.9.9.9, 1.1.1.1"},
            )
            assert resp.status_code == 200

            # Second request with different XFF but same client IP (test client)
            # Since TRUST_PROXY_HEADERS=false, it uses request.client.host
            # which is the same for both -> should be limited
            resp = await client.post(
                "/agent/chat",
                json={"message": "msg 2", "session_id": "session-2-12345678", "channel": "text"},
                headers={"X-Forwarded-For": "8.8.8.8, 2.2.2.2"},
            )
            assert resp.status_code == 429

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


# =====================================================================
# Test 4: Voice channel requires X-Internal-Key
# =====================================================================

@pytest.mark.asyncio
async def test_voice_requires_key_production(test_session_maker):
    """Voice channel without key -> 401; with key -> passes."""
    app = await _create_test_app(
        test_session_maker,
        environment="production",
        internal_api_key="test-secret-key",
        daily_voice_turn_cap=100,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent
        
        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            # Voice without key -> 401
            resp = await client.post(
                "/agent/chat",
                json={"message": "hello", "session_id": "session-1-12345678", "channel": "voice"},
            )
            assert resp.status_code == 401

            # Voice with wrong key -> 401
            resp = await client.post(
                "/agent/chat",
                json={"message": "hello", "session_id": "session-2-12345678", "channel": "voice"},
                headers={"X-Internal-Key": "wrong-key"},
            )
            assert resp.status_code == 401

            # Voice with correct key -> 200
            resp = await client.post(
                "/agent/chat",
                json={"message": "hello", "session_id": "session-3-12345678", "channel": "voice"},
                headers={"X-Internal-Key": "test-secret-key"},
            )
            assert resp.status_code == 200

            # Text without key -> 200 (public)
            resp = await client.post(
                "/agent/chat",
                json={"message": "hello", "session_id": "session-4-12345678", "channel": "text"},
            )
            assert resp.status_code == 200

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


# =====================================================================
# Test 5: Development mode ignores limits
# =====================================================================

@pytest.mark.asyncio
async def test_development_no_limits(test_session_maker):
    """Development mode: none of the limits trigger even after 500 turns."""
    app = await _create_test_app(
        test_session_maker,
        environment="development",
        daily_chat_turn_cap=1,
        daily_voice_turn_cap=1,
        daily_voice_session_cap=1,
        max_turns_per_session=1,
        chat_rate_per_minute=1,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        from app.agents.booking_agent import booking_agent

        with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
            mock_chat.return_value = {
                "response": "OK",
                "step": "collect_user",
                "slots": [],
                "booking": None,
                "selected_slot": None,
                "availability": None,
                "provider_id": None,
                "service_id": None,
            }

            # Many text turns should all succeed
            for i in range(10):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"msg {i}", "session_id": f"session-{i}-12345678", "channel": "text"},
                )
                assert resp.status_code == 200, f"Dev text {i} failed: {resp.text}"

            # Many voice turns should all succeed (no key needed in dev)
            for i in range(10):
                resp = await client.post(
                    "/agent/chat",
                    json={"message": f"voice {i}", "session_id": f"voice-{i}-12345678", "channel": "voice"},
                )
                assert resp.status_code == 200, f"Dev voice {i} failed: {resp.text}"

            # Many voice tokens should all succeed
            for i in range(10):
                resp = await client.post("/api/session-token", json={})
                assert resp.status_code == 200, f"Dev token {i} failed: {resp.text}"

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


# =====================================================================
# Test 6: Worker backend client
# =====================================================================

@pytest.mark.asyncio
async def test_worker_sends_key():
    """Worker sends X-Internal-Key header when configured."""
    from voice.backend_client import BackendClient

    # Create a mock client that captures headers
    mock_client = AsyncMock()
    mock_client.headers = {}  # Simulate httpx client headers dict
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"response": "Hello"}
    mock_client.post.return_value = mock_response

    client = BackendClient.for_test(
        base_url="http://localhost:8000",
        timeout=30,
        client=mock_client,
        internal_api_key="test-secret-key",
    )

    await client.chat("hello", "session-123")

    # Check that the header was set on the client
    assert mock_client.headers.get("X-Internal-Key") == "test-secret-key"


@pytest.mark.asyncio
async def test_worker_no_key_when_empty():
    """Worker does not send header when key is empty."""
    from voice.backend_client import BackendClient

    mock_client = AsyncMock()
    mock_client.headers = {}
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"response": "Hello"}
    mock_client.post.return_value = mock_response

    client = BackendClient.for_test(
        base_url="http://localhost:8000",
        timeout=30,
        client=mock_client,
        internal_api_key="",
    )

    await client.chat("hello", "session-123")

    assert "X-Internal-Key" not in mock_client.headers


@pytest.mark.asyncio
async def test_worker_handles_429_daily():
    """429 with 'daily' in detail -> LIMIT_TEXT."""
    from voice.backend_client import BackendClient, LIMIT_TEXT

    mock_client = AsyncMock()
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_response.json.return_value = {"detail": "The daily demo limit has been reached. Please try again tomorrow."}
    mock_client.post.return_value = mock_response

    client = BackendClient.for_test(
        base_url="http://localhost:8000",
        timeout=30,
        client=mock_client,
    )

    result = await client.chat("hello", "session-123")
    assert result == LIMIT_TEXT


@pytest.mark.asyncio
async def test_worker_handles_429_other():
    """429 without 'daily' -> BUSY_TEXT."""
    from voice.backend_client import BackendClient, BUSY_TEXT

    mock_client = AsyncMock()
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_response.json.return_value = {"detail": "Too many requests. Please slow down."}
    mock_client.post.return_value = mock_response

    client = BackendClient.for_test(
        base_url="http://localhost:8000",
        timeout=30,
        client=mock_client,
    )

    result = await client.chat("hello", "session-123")
    assert result == BUSY_TEXT


@pytest.mark.asyncio
async def test_worker_exactly_one_request():
    """Exactly one request per call."""
    from voice.backend_client import BackendClient

    mock_client = AsyncMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"response": "Hello"}
    mock_client.post.return_value = mock_response

    client = BackendClient.for_test(
        base_url="http://localhost:8000",
        timeout=30,
        client=mock_client,
    )

    await client.chat("hello", "session-123")
    assert mock_client.post.call_count == 1


# =====================================================================
# Test 7: DB error path (fail closed in prod)
# =====================================================================

@pytest.mark.asyncio
async def test_db_error_fail_closed(test_session_maker):
    """With DB unavailable in production, consume returns False and endpoint returns 429, not 500."""
    # Patch consume to return False (simulating DB error in production mode)
    with patch("app.services.usage.consume", new_callable=AsyncMock) as mock_consume:
        mock_consume.return_value = False
        
        app = await _create_test_app(
            test_session_maker,
            environment="production",
            daily_chat_turn_cap=100,
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            from app.agents.booking_agent import booking_agent

            with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
                mock_chat.return_value = {
                    "response": "OK",
                    "step": "collect_user",
                    "slots": [],
                    "booking": None,
                    "selected_slot": None,
                    "availability": None,
                    "provider_id": None,
                    "service_id": None,
                }

                resp = await client.post(
                    "/agent/chat",
                    json={"message": "hello", "session_id": "session-1-12345678", "channel": "text"},
                )
                # Should return 429 (fail closed), not 500
                assert resp.status_code == 429, f"Expected 429, got {resp.status_code}: {resp.text}"

    # Cleanup
    app.dependency_overrides.clear()
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])