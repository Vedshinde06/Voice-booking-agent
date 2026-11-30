"""
Pydantic schemas for availability API.
"""
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AvailabilitySlot(BaseModel):
    """Represents an available time slot."""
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


class AvailabilityResponse(BaseModel):
    """Response model for availability check."""
    provider_id: int = Field(..., description="Provider ID")
    service_id: int = Field(..., description="Service ID")
    check_date: date = Field(..., description="Date for which availability was checked", alias="date")
    timezone: str = Field(default="Asia/Kolkata", description="Timezone of the returned slots")
    slots: list[AvailabilitySlot] = Field(default_factory=list, description="Available time slots")


class AvailabilityRequest(BaseModel):
    """Request model for checking availability."""
    provider_id: int = Field(..., description="Provider ID", ge=1)
    service_id: int = Field(..., description="Service ID", ge=1)
    check_date: date = Field(..., description="Date to check availability for", alias="date")