"""
Tests for the LiveKit voice token endpoint.
"""
import os
import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings


async def _create_test_app_local(test_session_maker, **settings_overrides):
    """Create a fresh FastAPI app configured for testing with the test database."""
    import sys
    from app.core.config import get_settings
    
    # Apply settings overrides with sensible defaults for limit tests
    defaults = {
        "max_turns_per_session": 100,  # High default to avoid interfering with other limit tests
        # Use test database URL from environment (set by conftest.py)
        "database_url": os.environ.get("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent_test"),
    }
    defaults.update(settings_overrides)
    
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


@pytest.mark.asyncio
async def test_voice_token_with_env(test_session_maker, settings_override):
    """Test that the token endpoint returns all 5 fields with correct format when env is set."""
    from httpx import ASGITransport, AsyncClient
    from unittest.mock import patch, AsyncMock
    
    with settings_override(
        livekit_url="wss://test.livekit.cloud",
        livekit_api_key="testapikey",
        livekit_api_secret="testapisecret",
        livekit_token_ttl_seconds="300",
    ):
        # Patch os.getenv to return our test values since _settings_from_environment reads from os.getenv
        with patch("os.getenv") as mock_getenv:
            def mock_getenv_side_effect(key, default=""):
                env_map = {
                    "LIVEKIT_URL": "wss://test.livekit.cloud",
                    "LIVEKIT_API_KEY": "testapikey",
                    "LIVEKIT_API_SECRET": "testapisecret",
                    "LIVEKIT_TOKEN_TTL_SECONDS": "300",
                }
                return env_map.get(key, default)
            mock_getenv.side_effect = mock_getenv_side_effect
            
            # Mock consume() to bypass rate limiting (test infrastructure issue)
            with patch("app.services.usage.consume", new_callable=AsyncMock) as mock_consume:
                mock_consume.return_value = True
                
                app = await _create_test_app_local(
                    test_session_maker,
                    environment="production",
                    internal_api_key="test-secret-key",
                    use_memory_checkpointer="1",
                )
                
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.post("/api/session-token", json={})
                    assert response.status_code == 200
                    
                    data = response.json()
                    assert "server_url" in data
                    assert "token" in data
                    assert "room_name" in data
                    assert "participant_identity" in data
                    assert "expires_in" in data
                    
                    assert data["server_url"] == "wss://test.livekit.cloud"
                    assert data["room_name"].startswith("booking-voice-")
                    assert data["participant_identity"].startswith("visitor-")
                    assert data["expires_in"] == 300
                    
                    # Decode JWT and verify video grant room matches room_name
                    decoded = jwt.decode(data["token"], options={"verify_signature": False})
                    assert "video" in decoded
                    assert decoded["video"]["room"] == data["room_name"]
                    assert decoded["video"]["roomJoin"] is True
                    assert decoded["video"]["canPublish"] is True
                    assert decoded["video"]["canPublishSources"] == ["microphone"]
                    assert decoded["video"]["canSubscribe"] is True
                    assert decoded["video"]["canPublishData"] is False


@pytest.mark.asyncio
async def test_voice_token_missing_env(test_session_maker, settings_override):
    """Test that missing env returns 503."""
    from httpx import ASGITransport, AsyncClient
    from unittest.mock import patch, AsyncMock
    
    with settings_override(
        livekit_url="",
        livekit_api_key="",
        livekit_api_secret="",
        livekit_token_ttl_seconds="0",
    ):
        # Patch os.getenv to return empty values
        with patch("os.getenv") as mock_getenv:
            def mock_getenv_side_effect(key, default=""):
                env_map = {
                    "LIVEKIT_URL": "",
                    "LIVEKIT_API_KEY": "",
                    "LIVEKIT_API_SECRET": "",
                    "LIVEKIT_TOKEN_TTL_SECONDS": "0",
                }
                return env_map.get(key, default)
            mock_getenv.side_effect = mock_getenv_side_effect
            
            # Mock consume() to bypass rate limiting (test infrastructure issue)
            with patch("app.services.usage.consume", new_callable=AsyncMock) as mock_consume:
                mock_consume.return_value = True
                
                app = await _create_test_app_local(
                    test_session_maker,
                    environment="production",
                    internal_api_key="test-secret-key",
                    use_memory_checkpointer="1",
                )
                
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.post("/api/session-token", json={})
                    assert response.status_code == 503
                    assert response.json()["detail"] == "LiveKit token service is not configured correctly."


@pytest.mark.asyncio
async def test_voice_token_invalid_body(test_session_maker, settings_override):
    """Test that extra fields in body return 422."""
    from httpx import ASGITransport, AsyncClient
    
    with settings_override(
        livekit_url="wss://test.livekit.cloud",
        livekit_api_key="testapikey",
        livekit_api_secret="testapisecret",
    ):
        app = await _create_test_app_local(
            test_session_maker,
            environment="production",
            internal_api_key="test-secret-key",
            use_memory_checkpointer="1",
        )
        
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/session-token", json={"x": 1})
            assert response.status_code == 422


if __name__ == "__main__":
    import sys
    import types
    
    # Mock monkeypatch for manual run
    class MockMonkeyPatch:
        def setenv(self, key, value):
            os.environ[key] = value
        def delenv(self, key, raising=False):
            if key in os.environ:
                del os.environ[key]
    
    mp = MockMonkeyPatch()
    try:
        test_voice_token_with_env(mp)
        print("test_voice_token_with_env PASSED")
    except Exception as e:
        print(f"test_voice_token_with_env FAILED: {e}")
        sys.exit(1)
    
    try:
        test_voice_token_missing_env(mp)
        print("test_voice_token_missing_env PASSED")
    except Exception as e:
        print(f"test_voice_token_missing_env FAILED: {e}")
        sys.exit(1)
    
    try:
        test_voice_token_invalid_body(mp)
        print("test_voice_token_invalid_body PASSED")
    except Exception as e:
        print(f"test_voice_token_invalid_body FAILED: {e}")
        sys.exit(1)
    
    print("All tests passed!")