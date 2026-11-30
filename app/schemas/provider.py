"""Pydantic schemas for Provider model."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ProviderBase(BaseModel):
    """Base schema for Provider."""
    name: str = Field(..., min_length=1, max_length=255, description="Provider's name")
    specialization: str = Field(..., min_length=1, max_length=255, description="Provider's specialization")
    email: EmailStr = Field(..., description="Provider's email address")
    is_active: bool = Field(True, description="Whether the provider is active")


class ProviderCreate(ProviderBase):
    """Schema for creating a new provider."""


class ProviderUpdate(BaseModel):
    """Schema for updating an existing provider."""
    name: str | None = Field(None, min_length=1, max_length=255)
    specialization: str | None = Field(None, min_length=1, max_length=255)
    email: EmailStr | None = None
    is_active: bool | None = None


class ProviderResponse(ProviderBase):
    """Schema for provider response."""
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)