"""
Structured output schemas for LLM responses.

These Pydantic models define the expected structure of LLM outputs
for different booking conversation steps.
"""
from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class BookingIntent(str, Enum):
    """Intent classification for user messages."""
    BOOK = "book"                    # User wants to book an appointment
    CHANGE_DATE = "change_date"      # User wants to change the date
    CHANGE_PROVIDER = "change_provider"  # User wants to change provider
    CHANGE_SERVICE = "change_service"    # User wants to change service
    CANCEL = "cancel"                # User wants to cancel
    CONFIRM = "confirm"              # User confirms booking
    REJECT = "reject"                # User rejects/denies
    ASK_QUESTION = "ask_question"    # User asks a question
    PROVIDE_INFO = "provide_info"    # User provides information
    UNKNOWN = "unknown"              # Unclear intent


class CollectedBookingInfo(BaseModel):
    """
    Structured output for the collect_info step.

    Extracts provider, service, and date from user's free-text message.
    """
    provider_id: Optional[int] = Field(
        default=None,
        description="Provider ID if mentioned (e.g., 'Dr. Smith' -> 1)"
    )
    service_id: Optional[int] = Field(
        default=None,
        description="Service ID if mentioned (e.g., 'cleaning' -> 2)"
    )
    preferred_date: Optional[date] = Field(
        default=None,
        description="Preferred date in YYYY-MM-DD format"
    )
    intent: BookingIntent = Field(
        default=BookingIntent.PROVIDE_INFO,
        description="User's intent in this message"
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score for extracted information"
    )
    missing_fields: list[str] = Field(
        default_factory=list,
        description="List of fields still needed: provider, service, date"
    )

    @field_validator("preferred_date", mode="before")
    @classmethod
    def parse_date(cls, v: Optional[str]) -> Optional[date]:
        if v is None:
            return None
        if isinstance(v, date):
            return v
        # Try to parse various date formats
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%B %d, %Y", "%d %B %Y"):
            try:
                return date.fromisoformat(v) if fmt == "%Y-%m-%d" else None
            except ValueError:
                continue
        # Could not parse - return None, let validation handle it
        return None


class SlotSelection(BaseModel):
    """
    Structured output for the offer_slots step.

    Maps user's natural language to a slot index.
    """
    slot_index: Optional[int] = Field(
        default=None,
        ge=0,
        description="Zero-based index of selected slot"
    )
    intent: BookingIntent = Field(
        default=BookingIntent.PROVIDE_INFO,
        description="User's intent: confirm slot, change date, etc."
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score for selection"
    )
    requested_date: Optional[date] = Field(
        default=None,
        description="New date if user wants to change date"
    )


class ConfirmationIntent(BaseModel):
    """
    Structured output for the await_confirmation step.

    Classifies user's response as confirm, cancel, or change request.
    """
    intent: BookingIntent = Field(
        default=BookingIntent.UNKNOWN,
        description="User's intent: confirm, cancel, change_date, etc."
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score for classification"
    )
    requested_date: Optional[date] = Field(
        default=None,
        description="New date if user wants to change date"
    )


class LLMErrorResponse(BaseModel):
    """
    Structured output for LLM error recovery.

    Generates a contextual error message and suggested next step.
    """
    error_message: str = Field(
        description="User-friendly error message"
    )
    suggested_action: str = Field(
        description="Suggested next step for the user"
    )
    should_retry: bool = Field(
        default=True,
        description="Whether the operation should be retried"
    )


class BookingContext(BaseModel):
    """
    Context passed to LLM prompts for better understanding.
    """
    conversation_history: list[str] = Field(
        default_factory=list,
        description="Recent conversation messages"
    )
    available_slots: list[dict] = Field(
        default_factory=list,
        description="Currently offered slots (for slot selection)"
    )
    collected_info: dict = Field(
        default_factory=dict,
        description="Information already collected: provider_id, service_id, date"
    )
    current_step: str = Field(
        description="Current conversation step"
    )