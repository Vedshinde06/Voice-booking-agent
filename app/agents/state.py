"""
Conversation state schema for the Booking Agent.

Defines the state that flows through the LangGraph workflow.
"""
from datetime import date, datetime
from typing import Annotated, List, Optional, Union

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.booking import AvailabilityResponse, BookingResponse, TimeSlot


class BookingConversationState(BaseModel):
    """
    State for the booking conversation flow.

    This state is passed between LangGraph nodes and persists
    across conversation turns via the checkpointer.
    """
    model_config = ConfigDict(arbitrary_types_allowed=True, ser_json_timedelta="iso8601")

    # Conversation history (managed by LangGraph's add_messages)
    messages: Annotated[List[BaseMessage], add_messages] = Field(
        default_factory=list,
        description="Conversation message history"
    )

    # Collected booking information
    user_id: Optional[int] = Field(default=None, description="User ID (if authenticated)")
    user_name: Optional[str] = Field(default=None, description="User's full name")
    user_phone: Optional[str] = Field(default=None, description="User's phone number")
    provider_id: Optional[int] = Field(default=None, description="Selected provider ID")
    service_id: Optional[int] = Field(default=None, description="Selected service ID")
    date: Optional[date] = Field(default=None, description="Selected booking date")
    preferred_date: Optional[date] = Field(default=None, description="User's preferred date")
    preferred_time: Optional[str] = Field(default=None, description="User's preferred time (HH:MM)")

    # Availability results - store as dict for serialization
    availability: Optional[dict] = Field(
        default=None,
        description="Available slots from backend (serialized)"
    )
    offered_slots: List[dict] = Field(
        default_factory=list,
        description="Slots offered to user in current turn (serialized)"
    )

    # User selection
    selected_slot: Optional[dict] = Field(
        default=None,
        description="User's selected time slot (serialized)"
    )

    # Booking result
    booking: Optional[dict] = Field(
        default=None,
        description="Booking confirmation from backend (serialized)"
    )

    # Flow control
    current_step: str = Field(
        default="collect_user",
        description="Current step in the conversation flow"
    )
    turn_count: int = Field(
        default=0,
        description="Incremented once per incoming user message"
    )
    proposed_at_turn: int = Field(
        default=0,
        description="Turn count when propose_booking was last called"
    )
    missing_info: List[str] = Field(
        default_factory=list,
        description="List of missing required information"
    )
    error_message: Optional[str] = Field(
        default=None,
        description="Error message from last operation"
    )
    channel: str = Field(
        default="text",
        description="Channel type: text or voice"
    )
    last_user_message: str = Field(
        default="",
        description="The caller's last message text (set each turn, never logged)"
    )
    pending_identity: Optional[dict] = Field(
        default=None,
        description="Pending identity for voice readback: {name, phone, turn}"
    )
    awaiting_anything_else: bool = Field(
        default=False,
        description="Voice: the last reply confirmed a booking and asked if the caller needs anything else"
    )
    resolved_provider_id: Optional[int] = Field(
        default=None,
        description="Doctor the user chose this turn, resolved in code (set on the turn's first LLM step)"
    )
    end_call: bool = Field(
        default=False,
        description="Voice: this turn's reply is the final goodbye (reset every turn)"
    )
    phone_digit_buffer: str = Field(
        default="",
        description="Voice identity step: phone digits heard so far, joined across turns (never logged)"
    )
    extracted_phone: Optional[str] = Field(
        default=None,
        description="Voice identity step: the 10-digit phone extracted by code (never logged)"
    )
    booked_this_call: bool = Field(
        default=False,
        description=(
            "A booking was made in this call/chat (voice and chat). Persists across turns; "
            "the per-turn booking field is cleared every turn."
        ),
    )
    new_booking_started: bool = Field(
        default=False,
        description=(
            "A booking flow (availability check, proposal, or the caller asking about a "
            "booking/doctor) has started since the last confirmed booking. Cleared when a "
            "booking is confirmed. Voice: while False after a booking, a bare closing "
            "reply ends the call."
        ),
    )
    booking_summary: Optional[dict] = Field(
        default=None,
        description=(
            "Voice: the latest booking made in this call, kept for the rest of the call "
            "(provider_name, date ISO, start_time HH:MM, status). Not cleared per turn; "
            "replaced by a newer booking."
        ),
    )
    phone_digits_heard: int = Field(
        default=0,
        description="Voice identity step: digit count heard this turn (set on the turn's first LLM step)"
    )

    # LLM-related fields (Phase 2)
    pending_llm_call: bool = Field(
        default=False,
        description="Flag to prevent double-invocation of LLM"
    )
    last_llm_response: Optional[dict] = Field(
        default=None,
        description="Last LLM structured response for debugging/traceability"
    )
    raw_user_messages: List[str] = Field(
        default_factory=list,
        description="Raw user messages for full context to LLM"
    )

    def get_missing_required_fields(self) -> List[str]:
        """Return list of required fields that are still missing."""
        missing = []
        if self.provider_id is None:
            missing.append("provider")
        if self.service_id is None:
            missing.append("service")
        if self.preferred_date is None:
            missing.append("date")
        return missing

    def is_ready_for_availability_check(self) -> bool:
        """Check if we have enough info to check availability."""
        return self.provider_id is not None and self.service_id is not None and self.preferred_date is not None

    def is_ready_for_booking(self) -> bool:
        """Check if we have enough info to create a booking."""
        return (
            self.user_id is not None
            and self.provider_id is not None
            and self.service_id is not None
            and self.selected_slot is not None
        )