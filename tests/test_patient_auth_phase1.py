"""
Phase 1 patient auth tests: OTP challenges, sessions, and /patient/me.

These tests run against the PostgreSQL test database provided by conftest and
build a small app containing only the patient router.
"""
from __future__ import annotations

import importlib
import logging
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.crud.users import user_crud
from app.models.otp import OtpChallenge
from app.models.patient_session import PatientSession
from app.schemas.user import UserCreate
from app.services.patient_auth import hash_token, normalize_phone

PHONE = "9876543210"


@pytest_asyncio.fixture
async def patient_client(test_session_maker, monkeypatch):
    """Build an app with only the patient router and a test-DB session override."""
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("OTP_MODE", "demo")
    monkeypatch.setenv("SECRET_KEY", "phase1-test-secret")

    import app.core.config as config_module

    config_module.get_settings.cache_clear()

    # Rebinding after any config reload keeps the router on the current settings.
    import app.services.patient_auth as patient_service
    patient_router = importlib.import_module("app.routers.patient")

    importlib.reload(patient_service)
    importlib.reload(patient_router)

    # Import the current dependency after any module reloads so the override
    # targets the same object the freshly reloaded router captured.
    from app.core.database import get_db

    app = FastAPI()
    app.include_router(patient_router.router)

    async def override_get_db():
        async with test_session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, test_session_maker

    app.dependency_overrides.clear()
    config_module.get_settings.cache_clear()


async def _seed_user(session_maker, phone: str = PHONE) -> int:
    async with session_maker() as db:
        user = await user_crud.create(
            db,
            obj_in=UserCreate(name="Test User", phone=phone, email=None),
        )
        await db.commit()
        return user.id


async def _request_code(client: AsyncClient, phone: str = PHONE) -> str:
    response = await client.post("/patient/auth/request-otp", json={"phone": phone})
    assert response.status_code == 200, response.text
    code = response.json().get("demo_code")
    assert code is not None
    return code


async def _login(client: AsyncClient, phone: str = PHONE) -> str:
    code = await _request_code(client, phone)
    response = await client.post(
        "/patient/auth/verify-otp", json={"phone": phone, "code": code}
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


def test_normalize_phone_formats():
    assert normalize_phone("9876543210") == "9876543210"
    assert normalize_phone("+91 98765-43210") == "9876543210"
    assert normalize_phone("91 9876543210") == "9876543210"


def test_normalize_phone_rejects_invalid():
    from app.services.patient_auth import PatientAuthError

    for value in ["", "12345", "98765432101", "+1 (555) 010-9999"]:
        with pytest.raises(PatientAuthError):
            normalize_phone(value)


@pytest.mark.asyncio
async def test_request_otp_known_phone_returns_demo_code(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)

    response = await client.post(
        "/patient/auth/request-otp", json={"phone": PHONE}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["sent"] is True
    assert data["message"] == "If this number has bookings, a code was sent."
    assert data["retry_after_seconds"] == 60
    assert len(data["demo_code"]) == 6
    assert data["demo_code"].isdigit()


@pytest.mark.asyncio
async def test_request_otp_unknown_phone_is_generic(patient_client):
    client, _ = patient_client

    response = await client.post(
        "/patient/auth/request-otp", json={"phone": "9999999999"}
    )

    assert response.status_code == 200
    data = response.json()
    assert data == {
        "sent": True,
        "message": "If this number has bookings, a code was sent.",
        "retry_after_seconds": 60,
    }
    assert "demo_code" not in data


@pytest.mark.asyncio
async def test_demo_code_absent_when_otp_mode_disabled(patient_client, monkeypatch):
    client, session_maker = patient_client
    await _seed_user(session_maker)

    import app.core.config as config_module

    monkeypatch.setenv("OTP_MODE", "disabled")
    config_module.get_settings.cache_clear()

    response = await client.post(
        "/patient/auth/request-otp", json={"phone": PHONE}
    )

    assert response.status_code == 200
    assert "demo_code" not in response.json()


@pytest.mark.asyncio
async def test_wrong_code_is_generic_401_and_counts_attempt(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    code = await _request_code(client)
    wrong = "000000" if code != "000000" else "111111"

    response = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": wrong}
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_OTP"

    async with session_maker() as db:
        challenge = (
            await db.execute(
                select(OtpChallenge)
                .where(OtpChallenge.phone == PHONE)
                .order_by(OtpChallenge.id.desc())
            )
        ).scalars().first()
        assert challenge.attempts == 1


@pytest.mark.asyncio
async def test_five_wrong_attempts_lock_challenge(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    code = await _request_code(client)

    attempts = [f"{i:06d}" for i in range(10) if f"{i:06d}" != code][:5]
    for index, wrong in enumerate(attempts):
        response = await client.post(
            "/patient/auth/verify-otp", json={"phone": PHONE, "code": wrong}
        )
        if index < 4:
            assert response.status_code == 401, response.text
        else:
            assert response.status_code == 429, response.text
            assert response.json()["detail"]["code"] == "OTP_LOCKED"

    # Even the correct code is rejected once the challenge is locked.
    response = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": code}
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_expired_code_is_rejected(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    code = await _request_code(client)

    async with session_maker() as db:
        challenge = (
            await db.execute(
                select(OtpChallenge)
                .where(OtpChallenge.phone == PHONE)
                .order_by(OtpChallenge.id.desc())
            )
        ).scalars().first()
        challenge.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        await db.commit()

    response = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": code}
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_consumed_code_cannot_be_reused(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    code = await _request_code(client)

    first = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": code}
    )
    assert first.status_code == 200

    second = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": code}
    )
    assert second.status_code == 401


@pytest.mark.asyncio
async def test_resend_cooldown(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    await _request_code(client)

    response = await client.post(
        "/patient/auth/request-otp", json={"phone": PHONE}
    )

    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "OTP_COOLDOWN"


@pytest.mark.asyncio
async def test_request_otp_phone_rate_limit(patient_client):
    client, _ = patient_client
    phone = "9999999999"

    for _ in range(5):
        response = await client.post(
            "/patient/auth/request-otp", json={"phone": phone}
        )
        assert response.status_code == 200

    response = await client.post("/patient/auth/request-otp", json={"phone": phone})
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "RATE_LIMITED"


@pytest.mark.asyncio
async def test_request_otp_ip_rate_limit(patient_client):
    client, _ = patient_client

    for index in range(10):
        response = await client.post(
            "/patient/auth/request-otp", json={"phone": f"90000000{index:02d}"}
        )
        assert response.status_code == 200, response.text

    response = await client.post(
        "/patient/auth/request-otp", json={"phone": "9000000099"}
    )
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "RATE_LIMITED"


@pytest.mark.asyncio
async def test_verify_otp_ip_rate_limit(patient_client):
    client, _ = patient_client

    for _ in range(10):
        response = await client.post(
            "/patient/auth/verify-otp",
            json={"phone": "9999999999", "code": "123456"},
        )
        assert response.status_code == 401

    response = await client.post(
        "/patient/auth/verify-otp",
        json={"phone": "9999999999", "code": "123456"},
    )
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "RATE_LIMITED"


@pytest.mark.asyncio
async def test_patient_me_with_valid_token(patient_client):
    client, session_maker = patient_client
    user_id = await _seed_user(session_maker)
    token = await _login(client)

    response = await client.get(
        "/patient/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": user_id,
        "name": "Test User",
        "phone_masked": "•••••3210",
    }


@pytest.mark.asyncio
async def test_patient_me_rejects_missing_or_bad_token(patient_client):
    client, _ = patient_client

    missing = await client.get("/patient/me")
    assert missing.status_code == 401
    assert missing.json()["detail"]["code"] == "UNAUTHORIZED"

    bogus = await client.get(
        "/patient/me", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert bogus.status_code == 401


@pytest.mark.asyncio
async def test_expired_session_token_is_rejected(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    token = await _login(client)

    async with session_maker() as db:
        session = (await db.execute(select(PatientSession))).scalars().first()
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        await db.commit()

    response = await client.get(
        "/patient/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_logout_revokes_current_session(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    token = await _login(client)
    headers = {"Authorization": f"Bearer {token}"}

    logout = await client.post("/patient/auth/logout", headers=headers)
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}

    me = await client.get("/patient/me", headers=headers)
    assert me.status_code == 401

    again = await client.post("/patient/auth/logout", headers=headers)
    assert again.status_code == 401


@pytest.mark.asyncio
async def test_token_is_stored_only_as_hash(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)
    token = await _login(client)

    async with session_maker() as db:
        session = (await db.execute(select(PatientSession))).scalars().first()
        assert session.token_hash == hash_token(token)
        assert token != session.token_hash
        assert token not in session.token_hash


@pytest.mark.asyncio
async def test_session_lasts_thirty_minutes(patient_client):
    client, session_maker = patient_client
    await _seed_user(session_maker)

    before = datetime.now(timezone.utc)
    code = await _request_code(client)
    response = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": code}
    )
    assert response.status_code == 200

    expires_at = datetime.fromisoformat(response.json()["expires_at"])
    delta = expires_at - before
    assert timedelta(minutes=29, seconds=50) <= delta <= timedelta(minutes=30, seconds=10)


@pytest.mark.asyncio
async def test_no_phone_or_code_in_logs(patient_client, caplog):
    client, session_maker = patient_client
    await _seed_user(session_maker)

    caplog.set_level(logging.INFO)
    code = await _request_code(client)
    response = await client.post(
        "/patient/auth/verify-otp", json={"phone": PHONE, "code": code}
    )
    assert response.status_code == 200

    assert PHONE not in caplog.text
    assert code not in caplog.text
