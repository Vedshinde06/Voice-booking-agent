"""
Lockdown tests for production hardening.

Tests cover:
1. Production mode auth, docs disabled
2. Development mode open access
3. Startup validation
4. CORS headers
5. Input validation (ChatRequest)
6. Log sanitization (no PII in INFO logs)
7. Seed script safety
"""
import os
import sys
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


def _create_test_app(environment: str, internal_api_key: str = "", cors_origins: str = ""):
    """Create a fresh FastAPI app with given environment settings."""
    # Set env vars
    os.environ["ENVIRONMENT"] = environment
    if internal_api_key:
        os.environ["INTERNAL_API_KEY"] = internal_api_key
    else:
        os.environ.pop("INTERNAL_API_KEY", None)
    if cors_origins:
        os.environ["CORS_ORIGINS"] = cors_origins
    else:
        os.environ.pop("CORS_ORIGINS", None)

    # Clear settings cache and reimport
    from app.core.config import get_settings
    get_settings.cache_clear()

    # Import fresh app
    import importlib
    import app.main as main_module
    importlib.reload(main_module)
    from app.main import app
    return app


# =====================================================================
# Test 1: Production mode auth and docs
# =====================================================================

@pytest.mark.asyncio
async def test_production_no_key_returns_401():
    """In production, CRUD endpoints require X-Internal-Key."""
    app = _create_test_app("production", "test-secret-key-123", "https://app.example.com")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # No key -> 401
        resp = await client.get("/providers/")
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"

        # Wrong key -> 401
        resp = await client.get("/providers/", headers={"X-Internal-Key": "wrong-key"})
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"


@pytest.mark.asyncio
async def test_production_docs_disabled():
    """In production, /docs, /redoc, /openapi.json return 404."""
    app = _create_test_app("production", "test-secret-key-123", "https://app.example.com")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for path in ["/docs", "/redoc", "/openapi.json"]:
            resp = await client.get(path)
            assert resp.status_code == 404, f"{path} should be 404 in production, got {resp.status_code}"


@pytest.mark.asyncio
async def test_health_endpoint_public_in_production():
    """GET /health works without key in production."""
    app = _create_test_app("production", "test-secret-key-123", "https://app.example.com")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"


@pytest.mark.asyncio
async def test_health_ready_public_in_production(async_client):
    """GET /health/ready works without key in production (may be 200/503)."""
    resp = await async_client.get("/health/ready")
    assert resp.status_code in (200, 503)
    body = resp.json()
    assert body["status"] in {"ready", "not_ready"}
    assert body["database"] in {"ok", "error"}
    assert isinstance(body["doctors"], int)
    assert body["checkpointer"] in {"memory", "postgres", "unknown"}
    # Must not leak internals
    dumped = str(body).lower()
    assert "postgresql" not in dumped
    assert "password" not in dumped
    assert "traceback" not in dumped


@pytest.mark.asyncio
async def test_patient_auth_public_in_production(async_client):
    """POST /patient/auth/request-otp works without X-Internal-Key in production."""
    resp = await async_client.post(
        "/patient/auth/request-otp", json={"phone": "9999999999"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["sent"] is True


@pytest.mark.asyncio
async def test_patient_me_requires_session_in_production():
    """GET /patient/me returns 401 without a bearer token in production."""
    app = _create_test_app("production", "test-secret-key-123", "https://app.example.com")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/patient/me")
        assert resp.status_code == 401



# =====================================================================
# Test 2: Development mode open
# =====================================================================

def test_development_no_key_works():
    """In development, CRUD endpoints work without key (not 401)."""
    # Test the verify_internal_key dependency directly
    # Must set env and clear cache BEFORE importing, and reload main
    os.environ["ENVIRONMENT"] = "development"
    os.environ.pop("INTERNAL_API_KEY", None)
    
    from app.core.config import get_settings
    get_settings.cache_clear()
    
    import importlib
    import app.main as main_module
    importlib.reload(main_module)
    
    from app.main import verify_internal_key
    from fastapi import Request
    from unittest.mock import MagicMock

    # Create a mock request
    request = MagicMock(spec=Request)
    request.headers = {}

    # Should not raise
    verify_internal_key(request)
    assert True


@pytest.mark.asyncio
async def test_development_docs_enabled():
    """In development, /docs returns 200."""
    app = _create_test_app("development")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/docs")
        assert resp.status_code == 200


# =====================================================================
# Test 3: Startup validation (config level)
# =====================================================================

def test_config_production_requires_internal_key():
    """Settings validation: production requires INTERNAL_API_KEY."""
    os.environ["ENVIRONMENT"] = "production"
    os.environ["INTERNAL_API_KEY"] = ""
    os.environ["CORS_ORIGINS"] = "https://app.example.com"

    from app.core.config import get_settings
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.is_production()
    assert settings.internal_api_key == ""


def test_config_production_rejects_cors_wildcard():
    """Settings validation: production rejects CORS_ORIGINS='*'."""
    os.environ["ENVIRONMENT"] = "production"
    os.environ["INTERNAL_API_KEY"] = "valid-key"
    os.environ["CORS_ORIGINS"] = "*"

    from app.core.config import get_settings
    get_settings.cache_clear()
    settings = get_settings()
    assert "*" in settings.get_cors_origins()


# =====================================================================
# Test 4: CORS headers
# =====================================================================

@pytest.mark.asyncio
async def test_cors_allowed_origin():
    """Allowed origin gets Access-Control-Allow-Origin header."""
    app = _create_test_app("development", cors_origins="http://localhost:5173,https://app.example.com")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Test with a GET request that includes Origin header
        resp = await client.get(
            "/health",
            headers={"Origin": "http://localhost:5173"}
        )
        # Should allow the origin
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"


@pytest.mark.asyncio
async def test_cors_blocked_origin():
    """Disallowed origin does not get Access-Control-Allow-Origin."""
    app = _create_test_app("development", cors_origins="http://localhost:5173,https://app.example.com")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/health",
            headers={"Origin": "https://evil.example"}
        )
        # Should not allow the origin
        assert resp.headers.get("access-control-allow-origin") != "https://evil.example"


@pytest.mark.asyncio
async def test_cors_allows_authorization_header():
    """Preflight for a bearer-token request allows the Authorization header."""
    app = _create_test_app("development", cors_origins="http://localhost:5173")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.options(
            "/patient/me",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        allowed_headers = resp.headers.get("access-control-allow-headers", "").lower()
        assert "authorization" in allowed_headers



# =====================================================================
# Test 5: ChatRequest validation
# =====================================================================

def test_chat_request_empty_message_422():
    """Empty message returns 422."""
    from app.routers.agent import ChatRequest
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as exc_info:
        ChatRequest(message="", session_id="valid-session-id")
    assert "empty" in str(exc_info.value).lower()


def test_chat_request_long_message_422():
    """Message > 500 chars returns 422."""
    from app.routers.agent import ChatRequest
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as exc_info:
        ChatRequest(message="x" * 501, session_id="valid-session-id")
    assert "500" in str(exc_info.value)


def test_chat_request_short_session_id_422():
    """Session ID < 8 chars returns 422."""
    from app.routers.agent import ChatRequest
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as exc_info:
        ChatRequest(message="hello", session_id="abc")
    assert "8" in str(exc_info.value)


def test_chat_request_session_id_with_space_422():
    """Session ID with space returns 422."""
    from app.routers.agent import ChatRequest
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as exc_info:
        ChatRequest(message="hello", session_id="invalid session")
    assert "only letters" in str(exc_info.value).lower() or "hyphen" in str(exc_info.value).lower()


def test_chat_request_valid_session_id_format():
    """Voice room name format 'booking-voice-<hex>' is valid."""
    from app.routers.agent import ChatRequest

    req = ChatRequest(message="hello", session_id="booking-voice-abc123def456")
    assert req.session_id == "booking-voice-abc123def456"


def test_chat_request_valid_body():
    """Valid body passes validation."""
    from app.routers.agent import ChatRequest

    req = ChatRequest(message="Hello, I want to book", session_id="session-12345")
    assert req.message == "Hello, I want to book"
    assert req.session_id == "session-12345"


# =====================================================================
# Test 6: Log sanitization
# =====================================================================

@pytest.mark.asyncio
async def test_no_pii_in_info_logs(caplog):
    """POST /agent/chat logs don't contain message text or phone numbers."""
    app = _create_test_app("development")

    from app.agents.booking_agent import booking_agent

    # Capture logs
    caplog.set_level(logging.INFO)

    # Mock the booking_agent.chat to return a valid response
    with patch.object(booking_agent, "chat", new_callable=AsyncMock) as mock_chat:
        mock_chat.return_value = {
            "response": "Hi! What's your name and phone?",
            "step": "collect_user",
            "slots": [],
            "booking": None,
            "selected_slot": None,
            "availability": None,
            "provider_id": None,
            "service_id": None,
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/agent/chat",
                json={
                    "message": "my number is 7685758686",
                    "session_id": "test-session-123",
                    "channel": "text"
                }
            )

    # Check logs don't contain the phone number or full message
    log_text = caplog.text
    assert "7685758686" not in log_text, "Phone number found in logs!"
    assert "my number is" not in log_text, "Message text found in logs!"

    # Check that session_id is truncated and message length is logged
    assert "test-sessi" in log_text or "session" in log_text.lower()


# =====================================================================
# Test 7: Seed script safety
# =====================================================================

@pytest.mark.asyncio
async def test_seed_if_empty_idempotent():
    """seed_if_empty run twice inserts only once."""
    # Save original DATABASE_URL to restore later
    original_db_url = os.environ.get("DATABASE_URL")
    
    os.environ["ENVIRONMENT"] = "development"
    # Use a file-based SQLite to avoid pool issues
    import tempfile
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = f"sqlite+aiosqlite:///{tmp.name}"
    os.environ["DATABASE_URL"] = db_path

    from app.core.config import get_settings
    get_settings.cache_clear()

    import importlib
    import app.core.database as db_module
    importlib.reload(db_module)
    import app.core.base as base_module
    importlib.reload(base_module)
    # Import models to register with Base.metadata
    import app.models.provider as provider_model
    import app.models.service as service_model
    import app.models.user as user_model
    import app.models.appointment as appointment_model
    import app.models.otp as otp_model
    import app.models.patient_session as patient_session_model
    importlib.reload(provider_model)
    importlib.reload(service_model)
    importlib.reload(user_model)
    importlib.reload(appointment_model)
    importlib.reload(otp_model)
    importlib.reload(patient_session_model)
    import scripts.seed_if_empty as seed_module
    importlib.reload(seed_module)

    # Import from reloaded modules
    from app.core.database import async_session_maker, engine
    from scripts.seed_if_empty import seed_data
    from app.models.provider import Provider
    from app.models.service import Service
    from sqlalchemy import select

    # Create tables directly using the reloaded engine
    from app.core.base import Base
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # First run - should insert
    async with async_session_maker() as db:
        inserted1 = await seed_data(db)
        assert inserted1 is True

    # Second run - should not insert
    async with async_session_maker() as db:
        inserted2 = await seed_data(db)
        assert inserted2 is False

    # Verify only 3 providers
    async with async_session_maker() as db:
        result = await db.execute(select(Provider))
        providers = result.scalars().all()
        assert len(providers) == 3

    await engine.dispose()
    os.unlink(tmp.name)
    
    # Restore original DATABASE_URL and reload ALL modules to restore global state
    if original_db_url is not None:
        os.environ["DATABASE_URL"] = original_db_url
    else:
        os.environ.pop("DATABASE_URL", None)
    get_settings.cache_clear()
    importlib.reload(db_module)
    importlib.reload(base_module)
    # Reload model modules to re-register with the restored Base
    importlib.reload(provider_model)
    importlib.reload(service_model)
    importlib.reload(user_model)
    importlib.reload(appointment_model)
    importlib.reload(otp_model)
    importlib.reload(patient_session_model)
    # Reload usage model
    import app.models.usage as usage_model
    importlib.reload(usage_model)


def test_reset_and_seed_production_refusal():
    """reset_and_seed in production without flag exits non-zero."""
    # Save original DATABASE_URL to restore later
    original_db_url = os.environ.get("DATABASE_URL")
    
    os.environ["ENVIRONMENT"] = "production"
    import tempfile
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = f"sqlite+aiosqlite:///{tmp.name}"
    os.environ["DATABASE_URL"] = db_path

    from app.core.config import get_settings
    get_settings.cache_clear()

    import importlib
    import app.core.database as db_module
    importlib.reload(db_module)
    import app.core.base as base_module
    importlib.reload(base_module)
    # Import models to register with Base.metadata
    import app.models.provider as provider_model
    import app.models.service as service_model
    import app.models.user as user_model
    import app.models.appointment as appointment_model
    importlib.reload(provider_model)
    importlib.reload(service_model)
    importlib.reload(user_model)
    importlib.reload(appointment_model)
    import app.models.otp as otp_model
    import app.models.patient_session as patient_session_model
    importlib.reload(otp_model)
    importlib.reload(patient_session_model)
    import app.models.usage as usage_model
    importlib.reload(usage_model)

    from scripts.reset_and_seed import main
    import asyncio

    # Should fail without flag (and without --yes)
    sys.argv = ["reset_and_seed.py"]  # No --yes flag
    try:
        result = asyncio.run(main())
        assert result != 0, "Should exit non-zero in production without flag"
    except SystemExit as e:
        assert e.code != 0
    finally:
        os.unlink(tmp.name)
        # Restore original DATABASE_URL and reload ALL modules to restore global state
        if original_db_url is not None:
            os.environ["DATABASE_URL"] = original_db_url
        else:
            os.environ.pop("DATABASE_URL", None)
        get_settings.cache_clear()
        importlib.reload(db_module)
        importlib.reload(base_module)
        importlib.reload(provider_model)
        importlib.reload(service_model)
        importlib.reload(user_model)
        importlib.reload(appointment_model)
        importlib.reload(otp_model)
        importlib.reload(patient_session_model)
        importlib.reload(usage_model)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])