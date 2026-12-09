"""Patient OTP challenges and bearer sessions."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.crud.users import user_crud
from app.models.otp import OtpChallenge
from app.models.patient_session import PatientSession
from app.models.user import User

# OTP policy
OTP_TTL_SECONDS = 300
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
PATIENT_SESSION_TTL_SECONDS = 1800

# Rate limits
OTP_REQUEST_PER_PHONE_PER_HOUR = 5
OTP_REQUEST_PER_IP_PER_HOUR = 10
OTP_VERIFY_PER_IP_PER_10_MIN = 10
PATIENT_API_PER_MINUTE = 60

_DEV_OTP_SECRET = "dev-insecure-otp-secret"


class PatientAuthError(Exception):
    """Domain error for patient auth flows."""

    def __init__(self, message: str, code: str) -> None:
        self.message = message
        self.code = code
        super().__init__(message)


def normalize_phone(raw: str) -> str:
    """
    Normalize a phone number to the 10-digit format stored in users.phone.

    Strips non-digits, drops a leading country code "91" when 12 digits remain,
    and requires exactly 10 digits.
    """
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10:
        raise PatientAuthError("Enter a valid 10-digit phone number.", "INVALID_PHONE")
    return digits


def mask_phone(phone: str) -> str:
    """Return a display-safe phone value with only the last four digits."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 4:
        return "•••••"
    return f"•••••{digits[-4:]}"


def _otp_secret() -> str:
    settings = get_settings()
    if settings.secret_key:
        return settings.secret_key
    if settings.is_production():
        raise PatientAuthError("Server is misconfigured.", "SERVER_MISCONFIGURED")
    return _DEV_OTP_SECRET


def hash_otp_code(phone: str, code: str) -> str:
    """HMAC-SHA256 the phone-bound code so plaintext codes are never stored."""
    message = f"{phone}:{code}".encode("utf-8")
    return hmac.new(_otp_secret().encode("utf-8"), message, hashlib.sha256).hexdigest()


def hash_token(token: str) -> str:
    """Hash a bearer token for storage/lookup; the raw token never hits the DB."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def find_user_by_phone(db: AsyncSession, phone: str) -> User | None:
    """Reuse the existing CRUD helper for phone lookup."""
    return await user_crud.get_by_phone(db, phone)


async def create_otp_challenge(
    db: AsyncSession, *, phone: str
) -> tuple[OtpChallenge, str]:
    """
    Create a new OTP challenge for an existing user's phone.

    Returns (challenge, plain_code). Raises PatientAuthError("OTP_COOLDOWN")
    when the last challenge was created less than the resend cooldown ago.
    """
    now = datetime.now(timezone.utc)
    latest = (
        await db.execute(
            select(OtpChallenge)
            .where(OtpChallenge.phone == phone)
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if (
        latest is not None
        and latest.created_at is not None
        and latest.created_at > now - timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS)
    ):
        raise PatientAuthError(
            "Please wait before requesting another code.", "OTP_COOLDOWN"
        )

    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OtpChallenge(
        phone=phone,
        code_hash=hash_otp_code(phone, code),
        expires_at=now + timedelta(seconds=OTP_TTL_SECONDS),
        attempts=0,
    )
    db.add(challenge)
    await db.flush()
    return challenge, code


async def verify_otp_and_create_session(
    db: AsyncSession, *, phone: str, code: str
) -> tuple[str, datetime, User]:
    """
    Verify the latest OTP for a phone and create a patient session.

    Wrong codes increment the attempt counter. The caller is responsible for
    committing so those attempts (and lockouts) persist.
    """
    now = datetime.now(timezone.utc)
    challenge = (
        await db.execute(
            select(OtpChallenge)
            .where(OtpChallenge.phone == phone)
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    invalid = PatientAuthError("Invalid code.", "INVALID_OTP")

    if challenge is None or challenge.consumed_at is not None:
        raise invalid
    if challenge.expires_at <= now:
        raise invalid
    if challenge.attempts >= OTP_MAX_ATTEMPTS:
        raise invalid

    if not hmac.compare_digest(challenge.code_hash, hash_otp_code(phone, code)):
        challenge.attempts += 1
        await db.flush()
        if challenge.attempts >= OTP_MAX_ATTEMPTS:
            raise PatientAuthError(
                "Too many attempts. Request a new code.", "OTP_LOCKED"
            )
        raise invalid

    user = await user_crud.get_by_phone(db, phone)
    if user is None:
        raise invalid

    challenge.consumed_at = now
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=PATIENT_SESSION_TTL_SECONDS)
    db.add(
        PatientSession(
            token_hash=hash_token(token),
            user_id=user.id,
            expires_at=expires_at,
        )
    )
    await db.flush()
    return token, expires_at, user


async def get_patient_from_token(db: AsyncSession, token: str) -> User | None:
    """Return the session user when the token is active, unexpired, unrevoked."""
    now = datetime.now(timezone.utc)
    session = (
        await db.execute(
            select(PatientSession).where(
                PatientSession.token_hash == hash_token(token)
            )
        )
    ).scalar_one_or_none()

    if session is None or session.revoked_at is not None:
        return None
    if session.expires_at <= now:
        return None
    return session.user


async def revoke_patient_session(db: AsyncSession, token: str) -> bool:
    """Revoke an existing session. Returns False when the token is unknown."""
    now = datetime.now(timezone.utc)
    session = (
        await db.execute(
            select(PatientSession).where(
                PatientSession.token_hash == hash_token(token)
            )
        )
    ).scalar_one_or_none()

    if session is None or session.revoked_at is not None:
        return False
    session.revoked_at = now
    await db.flush()
    return True
