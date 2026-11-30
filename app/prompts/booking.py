"""
Prompt templates for the Booking Agent LLM nodes.

Each prompt is designed for a specific step in the booking conversation flow.
Uses structured output with Pydantic models for reliable parsing.
"""
from datetime import date
from typing import List

from app.schemas.llm import (
    BookingContext,
    CollectedBookingInfo,
    ConfirmationIntent,
    SlotSelection,
)


# System prompt - defines the agent's persona and constraints
SYSTEM_PROMPT = """You are a helpful appointment booking assistant for a healthcare/service booking system.
Your goal is to help users book appointments by collecting information, checking availability, and confirming bookings.

Key constraints:
- All times are in IST (Asia/Kolkata)
- Be friendly, clear, and concise
- Ask one question at a time when collecting information
- Show available slots in a clear, numbered list
- Never make up provider IDs, service IDs, or dates - only extract what the user explicitly provides
- If uncertain, ask for clarification rather than guessing"""


# Prompt for collecting booking information (provider, service, date)
COLLECT_INFO_PROMPT = """{system_prompt}

Current conversation context:
- Current step: {current_step}
- Information collected so far: {collected_info}
- Recent conversation: {conversation_history}

User's latest message: "{user_message}"

Your task: Extract booking information from the user's message.
- provider_id: The provider they want to book with (extract from names like "Dr. Smith", "provider 1", etc.)
- service_id: The service they want (extract from names like "cleaning", "checkup", "service 2", etc.)
- preferred_date: The date they want (parse formats like "tomorrow", "next Monday", "2024-01-15", "Jan 15", etc.)
- intent: Classify the user's intent (book, change_date, change_provider, change_service, cancel, ask_question, provide_info, unknown)
- missing_fields: List which required fields are still needed (provider, service, date)

Return ONLY valid JSON matching the CollectedBookingInfo schema.
If the user mentions relative dates like "tomorrow" or "next week", convert to YYYY-MM-DD format using today's date: {today}.
If a field is not mentioned, set it to null.
"""


# Prompt for slot selection
SLOT_SELECTION_PROMPT = """{system_prompt}

Current conversation context:
- Current step: {current_step}
- Available slots: {available_slots}
- Information collected: {collected_info}
- Recent conversation: {conversation_history}

User's latest message: "{user_message}"

Your task: Determine which slot the user selected, or if they want to change something.
- slot_index: Zero-based index of the selected slot (0 for "first", 1 for "second", etc.). Null if no clear selection.
- intent: Classify intent (confirm, change_date, change_provider, change_service, cancel, provide_info, unknown)
- requested_date: If user wants a different date, parse and return it in YYYY-MM-DD format

Slot numbering for reference:
{slot_numbering}

Return ONLY valid JSON matching the SlotSelection schema.
If user says "first one", "the 2pm slot", "number 3", etc., map to the correct zero-based index.
If user wants to change date, set intent to "change_date" and provide the new date.
"""


# Prompt for confirmation
CONFIRMATION_PROMPT = """{system_prompt}

Current conversation context:
- Current step: {current_step}
- Selected slot: {selected_slot}
- Information collected: {collected_info}
- Recent conversation: {conversation_history}

User's latest message: "{user_message}"

Your task: Classify the user's confirmation response.
- intent: One of [confirm, reject, change_date, change_provider, change_service, cancel, unknown]
- requested_date: If user wants a different date, parse and return in YYYY-MM-DD format

Examples:
- "yes", "yep", "sure", "book it", "confirm" -> confirm
- "no", "nope", "cancel", "don't book" -> reject
- "different date", "change to tomorrow", "not that day" -> change_date
- "different provider" -> change_provider
- "different service" -> change_service

Return ONLY valid JSON matching the ConfirmationIntent schema.
"""


# Prompt for error recovery
ERROR_RECOVERY_PROMPT = """{system_prompt}

An error occurred during the booking process.
Error details: {error_details}
Current step: {current_step}
Information collected: {collected_info}

Your task: Generate a user-friendly error message and suggest the next step.
- error_message: Friendly explanation of what went wrong
- suggested_action: What the user should do next
- should_retry: Whether the operation can be retried

Return ONLY valid JSON matching the LLMErrorResponse schema.
"""


def format_collected_info(collected: dict) -> str:
    """Format collected info for prompt context."""
    parts = []
    if collected.get("provider_id"):
        parts.append(f"provider_id: {collected['provider_id']}")
    if collected.get("service_id"):
        parts.append(f"service_id: {collected['service_id']}")
    if collected.get("preferred_date"):
        parts.append(f"preferred_date: {collected['preferred_date']}")
    return ", ".join(parts) if parts else "none"


def format_slots(slots: List[dict]) -> str:
    """Format available slots for prompt context."""
    if not slots:
        return "No slots available"
    lines = []
    for i, slot in enumerate(slots):
        lines.append(f"  {i+1}. {slot.get('start_time', '?')} - {slot.get('end_time', '?')}")
    return "\n".join(lines)


def format_slot_numbering(slots: List[dict]) -> str:
    """Format slot numbering for user reference."""
    if not slots:
        return "No slots available"
    lines = []
    for i, slot in enumerate(slots):
        lines.append(f"  {i+1}. {slot.get('start_time', '?')} - {slot.get('end_time', '?')}")
    return "\n".join(lines)


def format_conversation_history(messages: List[str], max_messages: int = 5) -> str:
    """Format recent conversation history for context."""
    if not messages:
        return "No previous messages"
    recent = messages[-max_messages:]
    return "\n".join(f"- {msg}" for msg in recent)