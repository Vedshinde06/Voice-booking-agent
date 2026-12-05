"""Pydantic schemas for User model."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserBase(BaseModel):
    """Base schema for User."""
    name: str = Field(..., min_length=1, max_length=255, description="User's full name")
    email: EmailStr | None = Field(None, description="User's email address")
    phone: str = Field(..., min_length=10, max_length=10, pattern=r"^\d{10}$", description="User's 10-digit phone number")


class UserCreate(UserBase):
    """Schema for creating a new user."""


class UserUpdate(BaseModel):
    """Schema for updating an existing user."""
    name: str | None = Field(None, min_length=1, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(None, min_length=10, max_length=10, pattern=r"^\d{10}$")


class UserResponse(UserBase):
    """Schema for user response."""
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)