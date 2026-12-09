"""Patient-facing OTP auth and protected endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limiter import get_client_ip, get_rate_limiter
from app.models.user import User
from app.schemas.patient import (
    PatientMeResponse,
    PatientRequestOtpRequest,
    PatientRequestOtpResponse,
    PatientUserInfo,
    PatientVerifyOtpRequest,
    PatientVerifyOtpResponse,
)
from app.services.patient_auth import (
    OTP_REQUEST_PER_IP_PER_HOUR,
    OTP_REQUEST_PER_PHONE_PER_HOUR,
    OTP_VERIFY_PER_IP_PER_10_MIN,
    PATIENT_API_PER_MINUTE,
    PatientAuthError,
    create_otp_challenge,
    find_user_by_phone,
    get_patient_from_token,
    hash_token,
    mask_phone,
    normalize_phone,
    revoke_patient_session,
    verify_otp_and_create_session,
)

router = APIRouter(prefix="/patient", tags=["Patient"])

_GENERIC_MESSAGE = "If this number has bookings, a code was sent."
_RETRY_AFTER_SECONDS = 60


def _generic_request_otp_response() -> PatientRequestOtpResponse:
    return PatientRequestOtpResponse(
        sent=True,
        message=_GENERIC_MESSAGE,
        retry_after_seconds=_RETRY_AFTER_SECONDS,
    )


def _unauthorized(message: str = "Not authenticated.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"message": message, "code": "UNAUTHORIZED"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _invalid_otp() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"message": "Invalid code.", "code": "INVALID_OTP"},
    )


def _extract_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise _unauthorized()
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise _unauthorized()
    return token


def _rate_limited(retry_after_seconds: int, code: str = "RATE_LIMITED") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "message": "Too many requests. Try again later.",
            "code": code,
            "retry_after_seconds": retry_after_seconds,
        },
    )


@router.post(
    "/auth/request-otp",
    response_model=PatientRequestOtpResponse,
    response_model_exclude_none=True,
)
async def request_otp(
    body: PatientRequestOtpRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PatientRequestOtpResponse:
    """Request a login code. Unknown numbers get the same generic response."""
    settings = get_settings()
    limiter = get_rate_limiter()
    client_ip = get_client_ip(request)

    allowed, retry_after = await limiter.check_and_consume(
        f"patient_otp_ip:{client_ip}", OTP_REQUEST_PER_IP_PER_HOUR, 3600
    )
    if not allowed:
        raise _rate_limited(retry_after)

    try:
        phone = normalize_phone(body.phone)
    except PatientAuthError:
        # Do not reveal whether the input looked like a real number.
        return _generic_request_otp_response()

    allowed, retry_after = await limiter.check_and_consume(
        f"patient_otp_phone:{phone}", OTP_REQUEST_PER_PHONE_PER_HOUR, 3600
    )
    if not allowed:
        raise _rate_limited(retry_after)

    user = await find_user_by_phone(db, phone)
    if user is None or settings.otp_mode != "demo":
        # No account, or delivery disabled: never include demo_code.
        return _generic_request_otp_response()

    try:
        _challenge, code = await create_otp_challenge(db, phone=phone)
    except PatientAuthError as exc:
        if exc.code == "OTP_COOLDOWN":
            raise _rate_limited(_RETRY_AFTER_SECONDS, "OTP_COOLDOWN")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": exc.message, "code": exc.code},
        )

    await db.commit()
    return PatientRequestOtpResponse(
        sent=True,
        message=_GENERIC_MESSAGE,
        retry_after_seconds=_RETRY_AFTER_SECONDS,
        demo_code=code,
    )


@router.post("/auth/verify-otp", response_model=PatientVerifyOtpResponse)
async def verify_otp(
    body: PatientVerifyOtpRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PatientVerifyOtpResponse:
    """Verify a code and return a bearer token plus masked user info."""
    limiter = get_rate_limiter()
    client_ip = get_client_ip(request)

    allowed, retry_after = await limiter.check_and_consume(
        f"patient_otp_verify_ip:{client_ip}", OTP_VERIFY_PER_IP_PER_10_MIN, 600
    )
    if not allowed:
        raise _rate_limited(retry_after)

    try:
        phone = normalize_phone(body.phone)
    except PatientAuthError:
        raise _invalid_otp()

    try:
        token, expires_at, user = await verify_otp_and_create_session(
            db, phone=phone, code=body.code.strip()
        )
    except PatientAuthError as exc:
        # Keep attempt counters and lockouts even though the request fails.
        await db.commit()
        if exc.code == "OTP_LOCKED":
            raise _rate_limited(_RETRY_AFTER_SECONDS, exc.code)
        raise _invalid_otp()

    await db.commit()
    return PatientVerifyOtpResponse(
        token=token,
        expires_at=expires_at,
        user=PatientUserInfo(
            id=user.id,
            name=user.name,
            phone_masked=mask_phone(user.phone),
        ),
    )


async def get_current_patient(
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve a bearer token to an active patient session."""
    token = _extract_bearer(authorization)
    user = await get_patient_from_token(db, token)
    if user is None:
        raise _unauthorized()

    allowed, retry_after = await get_rate_limiter().check_and_consume(
        f"patient_api:{hash_token(token)}", PATIENT_API_PER_MINUTE, 60
    )
    if not allowed:
        raise _rate_limited(retry_after)
    return user


@router.post("/auth/logout")
async def logout(
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Revoke the current session token."""
    token = _extract_bearer(authorization)
    revoked = await revoke_patient_session(db, token)
    await db.commit()
    if not revoked:
        raise _unauthorized()
    return {"ok": True}


@router.get("/me", response_model=PatientMeResponse)
async def me(current_user: User = Depends(get_current_patient)) -> PatientMeResponse:
    """Protected stub used to prove the session works end to end."""
    return PatientMeResponse(
        id=current_user.id,
        name=current_user.name,
        phone_masked=mask_phone(current_user.phone),
    )
