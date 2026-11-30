"""Pydantic schemas for Appointment model."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.appointment import AppointmentStatus


class AppointmentBase(BaseModel):
    """Base schema for Appointment."""
    user_id: int = Field(..., description="ID of the user booking the appointment")
    provider_id: int = Field(..., description="ID of the provider")
    service_id: int = Field(..., description="ID of the service")
    start_time: datetime = Field(..., description="Appointment start time (timezone-aware)")
    end_time: datetime = Field(..., description="Appointment end time (timezone-aware)")


class AppointmentCreate(AppointmentBase):
    """Schema for creating a new appointment."""


class AppointmentUpdate(BaseModel):
    """Schema for updating an existing appointment."""
    user_id: int | None = None
    provider_id: int | None = None
    service_id: int | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: AppointmentStatus | None = None


class AppointmentCancel(BaseModel):
    """Schema for cancelling an appointment."""
    reason: str | None = Field(None, max_length=500, description="Cancellation reason")


class AppointmentResponse(AppointmentBase):
    """Schema for appointment response."""
    id: int
    status: AppointmentStatus
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)