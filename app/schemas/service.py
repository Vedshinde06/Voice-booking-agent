"""Pydantic schemas for Service model."""

from pydantic import BaseModel, ConfigDict, Field


class ServiceBase(BaseModel):
    """Base schema for Service."""
    provider_id: int = Field(..., description="ID of the provider offering this service")
    name: str = Field(..., min_length=1, max_length=255, description="Service name")
    duration_minutes: int = Field(..., gt=0, description="Duration in minutes")
    price: float = Field(..., gt=0, description="Service price")


class ServiceCreate(ServiceBase):
    """Schema for creating a new service."""


class ServiceUpdate(BaseModel):
    """Schema for updating an existing service."""
    provider_id: int | None = None
    name: str | None = Field(None, min_length=1, max_length=255)
    duration_minutes: int | None = Field(None, gt=0)
    price: float | None = Field(None, gt=0)


class ServiceResponse(ServiceBase):
    """Schema for service response."""
    id: int

    model_config = ConfigDict(from_attributes=True)