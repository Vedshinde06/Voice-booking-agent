"""
Pydantic schemas for booking-related data models.

Aligned with FastAPI backend schemas:
- Uses integer IDs (provider_id, service_id, user_id)
- Matches API request/response format
"""
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BookingStatus(str, Enum):
    """Enumeration of possible booking statuses."""
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class TimeSlot(BaseModel):
    """Represents an available time slot from the backend API."""
    model_config = ConfigDict(populate_by_name=True)

    start_time: str = Field(..., description="Slot start time in HH:MM format (IST)")
    end_time: str = Field(..., description="Slot end time in HH:MM format (IST)")

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_time_format(cls, v: str) -> str:
        try:
            hour, minute = map(int, v.split(":"))
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError
        except ValueError:
            raise ValueError("Time must be in HH:MM format")
        return v


class AvailabilityRequest(BaseModel):
    """Request model for checking availability (matches backend API)."""
    provider_id: int = Field(..., description="Provider ID", ge=1)
    service_id: int = Field(..., description="Service ID", ge=1)
    check_date: date = Field(..., description="Date to check availability for", alias="date")

    @field_validator("check_date", mode="before")
    @classmethod
    def parse_date(cls, v):
        if isinstance(v, str):
            return date.fromisoformat(v)
        return v


class AvailabilityResponse(BaseModel):
    """Response model for availability check (matches backend API)."""
    provider_id: int = Field(..., description="Provider ID")
    service_id: int = Field(..., description="Service ID")
    check_date: date = Field(..., description="Date for which availability was checked", alias="date")
    timezone: str = Field(default="Asia/Kolkata", description="Timezone of the returned slots")
    slots: list[TimeSlot] = Field(default_factory=list, description="Available time slots")

    model_config = ConfigDict(populate_by_name=True)


class BookingRequest(BaseModel):
    """Request model for creating a booking (matches backend API AppointmentCreate)."""
    model_config = ConfigDict(populate_by_name=True)

    user_id: int = Field(..., description="User ID", ge=1)
    provider_id: int = Field(..., description="Provider ID", ge=1)
    service_id: int = Field(..., description="Service ID", ge=1)
    start_time: datetime = Field(..., description="Appointment start time (ISO format)")
    end_time: datetime = Field(..., description="Appointment end time (ISO format)")
    notes: str | None = Field(default=None, description="Optional notes for the booking")

    @field_validator("end_time")
    @classmethod
    def validate_time_order(cls, v: datetime, info) -> datetime:
        if "start_time" in info.data and v <= info.data["start_time"]:
            raise ValueError("end_time must be after start_time")
        return v


class BookingResponse(BaseModel):
    """Response model for booking operations (matches backend API AppointmentResponse)."""
    appointment_id: int = Field(..., description="Unique identifier for the appointment", alias="id")
    user_id: int = Field(..., description="User ID")
    provider_id: int = Field(..., description="Provider ID")
    service_id: int = Field(..., description="Service ID")
    start_time: datetime = Field(..., description="Appointment start time")
    end_time: datetime = Field(..., description="Appointment end time")
    status: str = Field(..., description="Current status of the appointment")
    notes: str | None = Field(default=None, description="Optional notes")
    created_at: datetime = Field(..., description="Booking creation timestamp")

    model_config = ConfigDict(populate_by_name=True, use_enum_values=True)


class BookingEnriched(BaseModel):
    """Enriched booking response for the UI with provider/service names."""
    appointment_id: int
    provider_id: int
    provider_name: str
    specialization: str
    service_id: int
    service_name: str
    start_time: str  # ISO 8601 with Asia/Kolkata offset (+05:30)
    end_time: str    # ISO 8601 with Asia/Kolkata offset (+05:30)
    status: str

    model_config = ConfigDict(populate_by_name=True)