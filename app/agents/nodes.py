"""
LangGraph nodes for the booking conversation flow.

Each node is an async function that takes the current state and returns updates.
"""
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Union

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import Command
from langgraph.prebuilt import ToolNode, tools_condition

from app.agents.state import BookingConversationState
from app.observability.logging_config import get_logger
from app.schemas.booking import AvailabilityRequest, BookingRequest, TimeSlot
from app.schemas.llm import BookingIntent
from app.services.llm.booking_intent import get_booking_intent_service
from app.services.llm.client import get_llm_client
from app.tools.availability import check_availability as check_availability_tool
from app.tools.booking import create_booking as create_booking_tool
from app.tools.booking import cancel_booking as cancel_booking_tool
from app.tools.booking_tools import BOOKING_TOOLS

logger = get_logger(__name__)

IST = __import__("zoneinfo").ZoneInfo("Asia/Kolkata")


# System prompt for the agent (kept for backward compatibility)
SYSTEM_PROMPT = """You are a helpful appointment booking assistant. Your goal is to help users book appointments by:

1. Collecting required information (service, provider, date, time)
2. Checking availability for the requested date
3. Offering available time slots
4. Booking the selected slot
5. Confirming the booking

Always be friendly, clear, and concise. Ask one question at a time when collecting information.
Show available slots in a clear, numbered list so users can easily select one.
All times are in IST (Asia/Kolkata)."""


def get_missing_info_message(state: BookingConversationState) -> str:
    """Generate a message asking for missing required information."""
    missing = state.get_missing_required_fields()
    if not missing:
        return ""

    prompts = {
        "provider": "Which provider would you like to book with? Please provide the provider ID.",
        "service": "Which service would you like? Please provide the service ID.",
        "date": "What date would you prefer? Please use YYYY-MM-DD format.",
    }

    if len(missing) == 1:
        return prompts[missing[0]]
    else:
        return f"I need a few details:\n" + "\n".join(f"- {prompts[m]}" for m in missing)


def slots_to_dict(slots: List[TimeSlot]) -> List[dict]:
    """Convert list of TimeSlot to list of dicts for serialization."""
    return [{"start_time": s.start_time, "end_time": s.end_time} for s in slots]


def dict_to_time_slot(d: dict) -> TimeSlot:
    """Convert dict to TimeSlot."""
    return TimeSlot(start_time=d["start_time"], end_time=d["end_time"])


def _get_last_user_message(state: BookingConversationState) -> Optional[str]:
    """Extract the last user message from state."""
    for msg in reversed(state.messages):
        if isinstance(msg, HumanMessage):
            content = msg.content
            if isinstance(content, str):
                return content.strip()
    return None


async def collect_info_node(state: BookingConversationState) -> Command:
    """
    Node: Collect missing required information from the user using LLM.

    Uses LLM to extract provider_id, service_id, and preferred_date from free text.
    Falls back to regex if LLM fails.
    """
    logger.info(f"collect_info_node: current state = {state.current_step}")

    # Prevent double-invocation
    if state.pending_llm_call:
        logger.warning("collect_info_node: LLM call already pending, skipping")
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Please wait, I'm processing your request...")],
                "current_step": "collect_info",
            }
        )

    # If we're in await_confirmation, route to await_confirmation node
    if state.current_step == "await_confirmation":
        return Command(
            goto="await_confirmation",
            update={"current_step": "await_confirmation"}
        )

    # If we already have availability data, route to offer_slots
    if state.offered_slots:
        return Command(
            goto="offer_slots",
            update={"current_step": "offer_slots"}
        )

    # If we have all required info but no availability yet, check availability
    if state.is_ready_for_availability_check():
        return Command(
            goto="check_availability",
            update={"current_step": "check_availability"}
        )

    # Get the last user message
    user_message = _get_last_user_message(state)
    if not user_message:
        # No user message - ask for missing info
        message = get_missing_info_message(state)
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content=message)],
                "current_step": "collect_info",
                "missing_info": state.get_missing_required_fields(),
            }
        )

    # Store raw message for context
    raw_messages = list(state.raw_user_messages)
    raw_messages.append(user_message)
    # Keep only last 10 messages
    if len(raw_messages) > 10:
        raw_messages = raw_messages[-10:]

    # Mark LLM call as pending
    update = {
        "pending_llm_call": True,
        "raw_user_messages": raw_messages,
    }

    try:
        # Call LLM to extract booking info
        intent_service = get_booking_intent_service()
        llm_result = await intent_service.collect_info(state, user_message)

        # Store LLM response for debugging (convert enums to values for serialization)
        llm_dump = llm_result.model_dump()
        if "intent" in llm_dump and hasattr(llm_dump["intent"], "value"):
            llm_dump["intent"] = llm_dump["intent"].value
        update["last_llm_response"] = llm_dump
        update["pending_llm_call"] = False

        # Update state with extracted information
        if llm_result.provider_id is not None:
            update["provider_id"] = llm_result.provider_id
        if llm_result.service_id is not None:
            update["service_id"] = llm_result.service_id
        if llm_result.preferred_date is not None:
            update["preferred_date"] = llm_result.preferred_date

        # Handle intent
        if llm_result.intent == BookingIntent.CHANGE_DATE:
            update["preferred_date"] = None
            update["offered_slots"] = []
            update["availability"] = None

        # Check if we now have all required info (check both state and update)
        provider_id = update.get("provider_id") or state.provider_id
        service_id = update.get("service_id") or state.service_id
        preferred_date = update.get("preferred_date") or state.preferred_date

        missing = []
        if provider_id is None:
            missing.append("provider")
        if service_id is None:
            missing.append("service")
        if preferred_date is None:
            missing.append("date")

        update["missing_info"] = missing

        # If we have all info, check availability
        if not missing and provider_id is not None and service_id is not None and preferred_date is not None:
            update["current_step"] = "check_availability"
            return Command(goto="check_availability", update=update)

        # Otherwise, ask for missing info
        if missing:
            prompts = {
                "provider": "Which provider would you like to book with?",
                "service": "Which service would you like?",
                "date": "What date would you prefer? (e.g., tomorrow, 2024-01-15, next Monday)",
            }
            if len(missing) == 1:
                message = prompts[missing[0]]
            else:
                message = "I need a few details:\n" + "\n".join(f"- {prompts[m]}" for m in missing)
        else:
            message = "Got it! Let me check availability..."

        update["messages"] = [AIMessage(content=message)]
        update["current_step"] = "collect_info"

        return Command(goto="__end__", update=update)

    except Exception as e:
        logger.error(f"collect_info_node LLM error: {e}")
        update["pending_llm_call"] = False
        update["error_message"] = str(e)

        # Fallback to basic message
        message = get_missing_info_message(state)
        update["messages"] = [AIMessage(content=message)]
        update["current_step"] = "collect_info"
        update["missing_info"] = state.get_missing_required_fields()

        return Command(goto="__end__", update=update)


async def check_availability_node(state: BookingConversationState) -> Command:
    """
    Node: Check availability for the requested provider, service, and date.

    Calls the backend API and returns available slots.
    """
    # Type guards for required fields
    assert state.provider_id is not None, "provider_id should be set"
    assert state.service_id is not None, "service_id should be set"
    assert state.preferred_date is not None, "preferred_date should be set"

    logger.info(f"check_availability_node: provider={state.provider_id}, service={state.service_id}, date={state.preferred_date}")

    try:
        request = AvailabilityRequest(
            provider_id=state.provider_id,
            service_id=state.service_id,
            date=state.preferred_date,  # Uses alias 'date'
        )
        response = await check_availability_tool(request)

        if not response.slots:
            message = f"No available slots for the selected date ({state.preferred_date}). Would you like to try a different date?"
            return Command(
                goto="__end__",
                update={
                    "messages": [AIMessage(content=message)],
                    "availability": response.model_dump(),
                    "offered_slots": [],
                    "current_step": "no_slots",
                    "preferred_date": None,  # Reset date so user can provide new one
                }
            )

        # Format slots for user display
        slots_text = "\n".join(
            f"{i+1}. {slot.start_time} - {slot.end_time}"
            for i, slot in enumerate(response.slots)
        )

        message = (
            f"Great! I found {len(response.slots)} available slot(s) for {state.preferred_date}:\n\n"
            f"{slots_text}\n\n"
            f"Please select a slot by number (1-{len(response.slots)}), "
            f"or let me know if you'd prefer a different date."
        )

        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content=message)],
                "availability": response.model_dump(),
                "offered_slots": slots_to_dict(response.slots),
                "current_step": "offer_slots",
            }
        )

    except Exception as e:
        logger.error(f"Availability check failed: {e}")
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content=f"Sorry, I couldn't check availability: {str(e)}")],
                "error_message": str(e),
                "current_step": "error",
            }
        )


async def offer_slots_node(state: BookingConversationState) -> Command:
    """
    Node: Handle user's slot selection using LLM.

    Maps natural language (e.g., "first one", "the 2pm slot", "number 3") to slot index.
    Falls back to regex parsing if LLM fails.
    """
    logger.info(f"offer_slots_node: processing user selection")

    # Prevent double-invocation
    if state.pending_llm_call:
        logger.warning("offer_slots_node: LLM call already pending, skipping")
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Please wait, I'm processing your request...")],
                "current_step": "offer_slots",
            }
        )

    # Get the last user message
    user_message = _get_last_user_message(state)
    if not user_message:
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Please select a slot by number.")],
                "current_step": "offer_slots",
            }
        )

    # Store raw message for context
    raw_messages = list(state.raw_user_messages)
    raw_messages.append(user_message)
    if len(raw_messages) > 10:
        raw_messages = raw_messages[-10:]

    # Mark LLM call as pending
    update = {
        "pending_llm_call": True,
        "raw_user_messages": raw_messages,
    }

    try:
        # Call LLM to interpret slot selection
        intent_service = get_booking_intent_service()
        llm_result = await intent_service.select_slot(state, user_message)

        # Store LLM response for debugging
        llm_dump = llm_result.model_dump()
        if "intent" in llm_dump and hasattr(llm_dump["intent"], "value"):
            llm_dump["intent"] = llm_dump["intent"].value
        update["last_llm_response"] = llm_dump
        update["pending_llm_call"] = False

        # Handle intent
        if llm_result.intent == BookingIntent.CHANGE_DATE:
            # User wants a different date
            update["preferred_date"] = None
            update["offered_slots"] = []
            update["availability"] = None
            update["current_step"] = "collect_info"
            if llm_result.requested_date:
                update["preferred_date"] = llm_result.requested_date
            update["messages"] = [AIMessage(content="Sure! What date would you prefer? (e.g., tomorrow, 2024-01-15, next Monday)")]
            return Command(goto="collect_info", update=update)

        elif llm_result.intent in (BookingIntent.CANCEL, BookingIntent.REJECT):
            update["current_step"] = "cancelled"
            update["messages"] = [AIMessage(content="No problem. Let me know if you'd like to book another time.")]
            return Command(goto="__end__", update=update)

        # Check if we have a valid slot selection
        if llm_result.slot_index is not None:
            slot_index = llm_result.slot_index
            if 0 <= slot_index < len(state.offered_slots):
                selected_slot_dict = state.offered_slots[slot_index]
                assert state.preferred_date is not None, "preferred_date should be set"
                slot_date = state.preferred_date

                message = f"You selected slot {slot_index + 1}: {selected_slot_dict['start_time']} - {selected_slot_dict['end_time']} on {slot_date}.\n\nConfirm booking? (yes/no)"

                update["messages"] = [AIMessage(content=message)]
                update["selected_slot"] = selected_slot_dict
                update["current_step"] = "await_confirmation"
                return Command(goto="__end__", update=update)
            else:
                # Invalid index - ask again
                update["messages"] = [AIMessage(content=f"Please select a valid slot (1-{len(state.offered_slots)}).")]
                update["current_step"] = "offer_slots"
                return Command(goto="__end__", update=update)

        # No clear selection - ask for clarification
        update["messages"] = [AIMessage(content=f"Please select a slot by number (1-{len(state.offered_slots)}), or say 'different date' to choose another day.")]
        update["current_step"] = "offer_slots"
        return Command(goto="__end__", update=update)

    except Exception as e:
        logger.error(f"offer_slots_node LLM error: {e}")
        update["pending_llm_call"] = False
        update["error_message"] = str(e)

        # Fallback to basic parsing
        return await _fallback_offer_slots(state, user_message, update)


async def _fallback_offer_slots(state: BookingConversationState, user_message: str, update: dict) -> Command:
    """Fallback slot selection using regex parsing."""
    import re

    # Try to parse slot number
    try:
        slot_index = int(user_message.strip()) - 1
        if 0 <= slot_index < len(state.offered_slots):
            selected_slot_dict = state.offered_slots[slot_index]
            assert state.preferred_date is not None, "preferred_date should be set"
            slot_date = state.preferred_date

            message = f"You selected slot {slot_index + 1}: {selected_slot_dict['start_time']} - {selected_slot_dict['end_time']} on {slot_date}.\n\nConfirm booking? (yes/no)"

            update["messages"] = [AIMessage(content=message)]
            update["selected_slot"] = selected_slot_dict
            update["current_step"] = "await_confirmation"
            update["pending_llm_call"] = False
            return Command(goto="__end__", update=update)
    except ValueError:
        pass

    # Check for "first", "second", etc.
    ordinal_map = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}
    msg_lower = user_message.lower()
    for word, idx in ordinal_map.items():
        if word in msg_lower and idx < len(state.offered_slots):
            selected_slot_dict = state.offered_slots[idx]
            assert state.preferred_date is not None, "preferred_date should be set"
            slot_date = state.preferred_date

            message = f"You selected slot {idx + 1}: {selected_slot_dict['start_time']} - {selected_slot_dict['end_time']} on {slot_date}.\n\nConfirm booking? (yes/no)"

            update["messages"] = [AIMessage(content=message)]
            update["selected_slot"] = selected_slot_dict
            update["current_step"] = "await_confirmation"
            update["pending_llm_call"] = False
            return Command(goto="__end__", update=update)

    # Check for date change
    date_pattern = re.search(r'\b(\d{4}-\d{2}-\d{2})\b', user_message)
    wants_date_change = (
        date_pattern is not None
        or any(word in msg_lower for word in ["different", "other", "another", "date", "change"])
    )
    if wants_date_change:
        update["preferred_date"] = None
        update["offered_slots"] = []
        update["availability"] = None
        update["current_step"] = "collect_info"
        if date_pattern:
            try:
                update["preferred_date"] = date.fromisoformat(date_pattern.group(1))
            except ValueError:
                pass
        update["messages"] = [AIMessage(content="Sure! What date would you prefer? (e.g., tomorrow, 2024-01-15, next Monday)")]
        update["pending_llm_call"] = False
        return Command(goto="collect_info", update=update)

    # Check for cancel
    if any(word in msg_lower for word in ["cancel", "no", "never mind", "stop"]):
        update["current_step"] = "cancelled"
        update["messages"] = [AIMessage(content="No problem. Let me know if you'd like to book another time.")]
        update["pending_llm_call"] = False
        return Command(goto="__end__", update=update)

    # No match - ask again
    update["messages"] = [AIMessage(content=f"Please select a slot by number (1-{len(state.offered_slots)}), or say 'different date' to choose another day.")]
    update["current_step"] = "offer_slots"
    update["pending_llm_call"] = False
    return Command(goto="__end__", update=update)


async def book_appointment_node(state: BookingConversationState) -> Command:
    """
    Node: Create the booking with the selected slot.

    Calls the backend API to create the appointment.
    """
    logger.info(f"book_appointment_node: creating booking for user={state.user_id}")

    if not state.is_ready_for_booking():
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Missing information for booking. Please start over.")],
                "current_step": "error",
            }
        )

    # Check if user confirmed
    last_message: Optional[str] = None
    for msg in reversed(state.messages):
        if isinstance(msg, HumanMessage):
            content = msg.content
            if isinstance(content, str):
                last_message = content.strip().lower()
            break

    if last_message not in ("yes", "y", "confirm", "book it", "book"):
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Booking cancelled. Let me know if you'd like to try again.")],
                "current_step": "cancelled",
            }
        )

    # Build datetime from selected slot and preferred date
    assert state.preferred_date is not None, "preferred_date should be set"
    assert state.selected_slot is not None, "selected_slot should be set"
    slot_date = state.preferred_date
    start_time = datetime.combine(slot_date, time.fromisoformat(state.selected_slot["start_time"])).replace(tzinfo=IST)
    end_time = datetime.combine(slot_date, time.fromisoformat(state.selected_slot["end_time"])).replace(tzinfo=IST)

    # Type guards for required fields
    assert state.user_id is not None, "user_id should be set"
    assert state.provider_id is not None, "provider_id should be set"
    assert state.service_id is not None, "service_id should be set"

    try:
        request = BookingRequest(
            user_id=state.user_id,
            provider_id=state.provider_id,
            service_id=state.service_id,
            start_time=start_time,
            end_time=end_time,
        )
        booking = await create_booking_tool(request)

        message = (
            f"Booking confirmed!\n\n"
            f"Appointment ID: {booking.appointment_id}\n"
            f"Date: {slot_date}\n"
            f"Time: {state.selected_slot['start_time']} - {state.selected_slot['end_time']} (IST)\n"
            f"Status: {booking.status}"
        )

        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content=message)],
                "booking": booking.model_dump(),
                "current_step": "completed",
            }
        )

    except Exception as e:
        logger.error(f"Booking failed: {e}")
        error_msg = str(e)
        if "no longer available" in error_msg.lower() or "409" in error_msg:
            # Slot taken - re-check availability
            return Command(
                goto="check_availability",
                update={
                    "messages": [AIMessage(content="That slot was just booked by someone else. Let me check current availability...")],
                    "selected_slot": None,
                    "current_step": "check_availability",
                }
            )
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content=f"Booking failed: {error_msg}")],
                "error_message": error_msg,
                "current_step": "error",
            }
        )


async def await_confirmation_node(state: BookingConversationState) -> Command:
    """
    Node: Handle user's booking confirmation using LLM.

    Classifies natural language responses as confirm, cancel, change_date, etc.
    Falls back to string matching if LLM fails.
    """
    logger.info(f"await_confirmation_node: processing confirmation")

    # Prevent double-invocation
    if state.pending_llm_call:
        logger.warning("await_confirmation_node: LLM call already pending, skipping")
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Please wait, I'm processing your request...")],
                "current_step": "await_confirmation",
            }
        )

    # Get the last user message
    user_message = _get_last_user_message(state)
    if not user_message:
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Please confirm with yes or no.")],
                "current_step": "await_confirmation",
            }
        )

    # Store raw message for context
    raw_messages = list(state.raw_user_messages)
    raw_messages.append(user_message)
    if len(raw_messages) > 10:
        raw_messages = raw_messages[-10:]

    # Mark LLM call as pending
    update = {
        "pending_llm_call": True,
        "raw_user_messages": raw_messages,
    }

    try:
        # Call LLM to classify confirmation
        intent_service = get_booking_intent_service()
        llm_result = await intent_service.classify_confirmation(state, user_message)

        # Store LLM response for debugging
        llm_dump = llm_result.model_dump()
        if "intent" in llm_dump and hasattr(llm_dump["intent"], "value"):
            llm_dump["intent"] = llm_dump["intent"].value
        update["last_llm_response"] = llm_dump
        update["pending_llm_call"] = False

        # Handle intent
        if llm_result.intent == BookingIntent.CONFIRM:
            update["current_step"] = "book_appointment"
            return Command(goto="book_appointment", update=update)

        elif llm_result.intent == BookingIntent.CHANGE_DATE:
            update["preferred_date"] = None
            update["offered_slots"] = []
            update["availability"] = None
            update["selected_slot"] = None
            update["current_step"] = "collect_info"
            if llm_result.requested_date:
                update["preferred_date"] = llm_result.requested_date
            update["messages"] = [AIMessage(content="Sure! What date would you prefer? (e.g., tomorrow, 2024-01-15, next Monday)")]
            return Command(goto="collect_info", update=update)

        elif llm_result.intent in (BookingIntent.CHANGE_PROVIDER, BookingIntent.CHANGE_SERVICE):
            # Reset to collect_info to get new provider/service
            if llm_result.intent == BookingIntent.CHANGE_PROVIDER:
                update["provider_id"] = None
            else:
                update["service_id"] = None
            update["offered_slots"] = []
            update["availability"] = None
            update["selected_slot"] = None
            update["current_step"] = "collect_info"
            update["messages"] = [AIMessage(content="No problem. Let's start over with the new details.")]
            return Command(goto="collect_info", update=update)

        elif llm_result.intent in (BookingIntent.REJECT, BookingIntent.CANCEL):
            update["current_step"] = "cancelled"
            update["selected_slot"] = None
            update["messages"] = [AIMessage(content="No problem. Let me know if you'd like to book another time.")]
            return Command(goto="__end__", update=update)

        else:
            # Unknown intent - ask for clarification
            update["messages"] = [AIMessage(content="Please confirm with 'yes' to book, 'no' to cancel, or let me know if you'd like to change the date.")]
            update["current_step"] = "await_confirmation"
            return Command(goto="__end__", update=update)

    except Exception as e:
        logger.error(f"await_confirmation_node LLM error: {e}")
        update["pending_llm_call"] = False
        update["error_message"] = str(e)

        # Fallback to basic string matching
        return await _fallback_await_confirmation(state, user_message, update)


async def _fallback_await_confirmation(state: BookingConversationState, user_message: str, update: dict) -> Command:
    """Fallback confirmation classification using string matching."""
    msg_lower = user_message.lower().strip()

    if msg_lower in ("yes", "y", "confirm", "book it", "book", "sure", "ok", "okay", "please"):
        update["current_step"] = "book_appointment"
        update["pending_llm_call"] = False
        return Command(goto="book_appointment", update=update)

    elif msg_lower in ("no", "n", "cancel", "don't", "nope", "never mind", "cancel it"):
        update["current_step"] = "cancelled"
        update["selected_slot"] = None
        update["messages"] = [AIMessage(content="No problem. Let me know if you'd like to book another time.")]
        update["pending_llm_call"] = False
        return Command(goto="__end__", update=update)

    elif any(word in msg_lower for word in ["different date", "change date", "another date", "other date", "reschedule"]):
        update["preferred_date"] = None
        update["offered_slots"] = []
        update["availability"] = None
        update["selected_slot"] = None
        update["current_step"] = "collect_info"
        update["messages"] = [AIMessage(content="Sure! What date would you prefer? (e.g., tomorrow, 2024-01-15, next Monday)")]
        update["pending_llm_call"] = False
        return Command(goto="collect_info", update=update)

    elif any(word in msg_lower for word in ["different provider", "change provider", "another provider"]):
        update["provider_id"] = None
        update["offered_slots"] = []
        update["availability"] = None
        update["selected_slot"] = None
        update["current_step"] = "collect_info"
        update["messages"] = [AIMessage(content="No problem. Which provider would you like instead?")]
        update["pending_llm_call"] = False
        return Command(goto="collect_info", update=update)

    elif any(word in msg_lower for word in ["different service", "change service", "another service"]):
        update["service_id"] = None
        update["offered_slots"] = []
        update["availability"] = None
        update["selected_slot"] = None
        update["current_step"] = "collect_info"
        update["messages"] = [AIMessage(content="No problem. Which service would you like instead?")]
        update["pending_llm_call"] = False
        return Command(goto="collect_info", update=update)

    else:
        # Unknown - ask for clarification
        update["messages"] = [AIMessage(content="Please confirm with 'yes' to book, 'no' to cancel, or let me know if you'd like to change the date.")]
        update["current_step"] = "await_confirmation"
        update["pending_llm_call"] = False
        return Command(goto="__end__", update=update)


async def llm_error_handler_node(state: BookingConversationState) -> Command:
    """
    Node: Handle LLM errors gracefully.

    Generates contextual error messages and suggests next steps.
    """
    logger.info(f"llm_error_handler_node: handling error: {state.error_message}")

    try:
        intent_service = get_booking_intent_service()
        llm_result = await intent_service.generate_error_response(
            Exception(state.error_message or "Unknown error"),
            state.current_step,
            {
                "provider_id": state.provider_id,
                "service_id": state.service_id,
                "preferred_date": state.preferred_date.isoformat() if state.preferred_date else None,
            }
        )

        message = f"{llm_result.error_message}\n\n{llm_result.suggested_action}"

        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content=message)],
                "current_step": state.current_step,
            }
        )
    except Exception as e:
        logger.error(f"llm_error_handler_node failed: {e}")
        # Ultimate fallback
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Sorry, something went wrong. Please try again or start over.")],
                "current_step": "error",
            }
        )


# New nodes for tool-calling architecture
# ----------------------------------------------------------------------

# LLM with bound tools
_llm_with_tools = None


def get_llm_with_tools():
    """Get or create the LLM with tools bound."""
    global _llm_with_tools
    if _llm_with_tools is None:
        _llm_with_tools = get_llm_client().client_with_tools
    return _llm_with_tools


def _build_system_prompt(state: BookingConversationState) -> str:
    """Build system prompt with current state context."""
    # Current collected info
    info_parts = []
    if state.provider_id:
        info_parts.append(f"provider_id={state.provider_id}")
    if state.service_id:
        info_parts.append(f"service_id={state.service_id}")
    if state.preferred_date:
        info_parts.append(f"preferred_date={state.preferred_date}")
    if state.offered_slots:
        slots_str = ", ".join(f"{i+1}: {s['start_time']}-{s['end_time']}" for i, s in enumerate(state.offered_slots))
        info_parts.append(f"offered_slots=[{slots_str}]")
    if state.selected_slot:
        info_parts.append(f"selected_slot={state.selected_slot['start_time']}-{state.selected_slot['end_time']}")
    
    state_context = ""
    if info_parts:
        state_context = f"\n\nCurrent booking state: {', '.join(info_parts)}"
    
    return SYSTEM_PROMPT + state_context + f"\n\nCurrent step: {state.current_step}"


async def chat_node(state: BookingConversationState) -> Command:
    """
    Chat node: LLM with bound tools decides to call a tool or respond to user.
    
    This is the single LLM node that handles all conversation turns.
    The LLM decides which tool to call based on the conversation state and user message.
    """
    logger.info(f"chat_node: current_step={state.current_step}, messages={len(state.messages)}")
    
    # Build messages with system prompt + state context
    system_prompt = _build_system_prompt(state)
    messages = [SystemMessage(content=system_prompt)] + list(state.messages)
    
    # Prevent double-invocation
    if state.pending_llm_call:
        logger.warning("chat_node: LLM call already pending, skipping")
        return Command(
            goto="__end__",
            update={
                "messages": [AIMessage(content="Please wait, I'm processing your request...")],
                "current_step": state.current_step,
            }
        )
    
    # Mark LLM call as pending
    update = {"pending_llm_call": True}
    
    try:
        # Call LLM with tools
        llm_with_tools = get_llm_with_tools()
        response = await llm_with_tools.ainvoke(messages)
        
        update["pending_llm_call"] = False
        update["messages"] = [response]
        
        return Command(goto="__end__", update=update)
        
    except Exception as e:
        logger.error(f"chat_node LLM error: {e}")
        update["pending_llm_call"] = False
        update["error_message"] = str(e)
        update["messages"] = [AIMessage(content="Sorry, something went wrong. Please try again.")]
        update["current_step"] = "error"
        return Command(goto="__end__", update=update)


# ToolNode with all booking tools
tool_node = ToolNode(BOOKING_TOOLS)


# Node mapping for the graph (backward compatible)
NODES = {
    "collect_info": collect_info_node,
    "check_availability": check_availability_node,
    "offer_slots": offer_slots_node,
    "await_confirmation": await_confirmation_node,
    "book_appointment": book_appointment_node,
    "llm_error_handler": llm_error_handler_node,
    # New tool-calling nodes
    "chat_node": chat_node,
    "tools": tool_node,
}