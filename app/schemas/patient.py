"""Pydantic schemas for patient OTP/session endpoints."""
from datetime import datetime
from pydantic import BaseModel, Field


class PatientRequestOtpRequest(BaseModel):
    phone: str = Field(..., min_length=1, max_length=30, description="Phone number")


class PatientRequestOtpResponse(BaseModel):
    sent: bool = True
    message: str
    retry_after_seconds: int = 60
    demo_code: str | None = None


class PatientVerifyOtpRequest(BaseModel):
    phone: str = Field(..., min_length=1, max_length=30)
    code: str = Field(..., min_length=4, max_length=10)


class PatientUserInfo(BaseModel):
    id: int
    name: str
    phone_masked: str


class PatientVerifyOtpResponse(BaseModel):
    token: str
    expires_at: datetime
    user: PatientUserInfo


class PatientMeResponse(BaseModel):
    id: int
    name: str
    phone_masked: str