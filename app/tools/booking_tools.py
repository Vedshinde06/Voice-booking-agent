"""
Booking Tools for LangGraph ToolNode.

These tools wrap the backend booking logic so the LLM can call them.
The backend handles all actual booking operations - LLM only decides which tool to call and extracts parameters.
"""
from datetime import date, datetime, time
from typing import Annotated, List, Optional

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool, InjectedToolCallId
from langgraph.prebuilt import InjectedState
from langgraph.types import Command

from app.schemas.booking import AvailabilityRequest, BookingRequest, TimeSlot
from app.tools.availability import check_availability as check_availability_backend
from app.tools.booking import create_booking as create_booking_backend
from app.agents.state import BookingConversationState
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

IST = __import__("zoneinfo").ZoneInfo("Asia/Kolkata")


@tool
async def check_availability(
    provider_id: int,
    service_id: int,
    preferred_date: str,  # YYYY-MM-DD
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[BookingConversationState, InjectedState],
) -> Command:
    """
    Check available time slots for a provider, service, and date.
    
    Backend handles the actual availability check via API.
    Updates state with offered_slots and availability.
    """
    logger.info(f"check_availability tool: provider={provider_id}, service={service_id}, date={preferred_date}")
    
    try:
        # Parse date
        parsed_date = date.fromisoformat(preferred_date)
        
        request = AvailabilityRequest(
            provider_id=provider_id,
            service_id=service_id,
            date=parsed_date,
        )
        response = await check_availability_backend(request)
        
        if not response.slots:
            message = f"No available slots for {preferred_date}. Would you like to try a different date?"
            return Command(
                update={
                    "messages": [
                        ToolMessage(content="No slots available", tool_call_id=tool_call_id),
                        AIMessage(content=message),
                    ],
                    "availability": response.model_dump(),
                    "offered_slots": [],
                    "preferred_date": None,  # Reset so user can provide new date
                    "current_step": "no_slots",
                }
            )
        
        # Format slots for user display
        slots_text = "\n".join(
            f"{i+1}. {slot.start_time} - {slot.end_time}"
            for i, slot in enumerate(response.slots)
        )
        
        message = (
            f"Great! I found {len(response.slots)} available slot(s) for {preferred_date}:\n\n"
            f"{slots_text}\n\n"
            f"Please select a slot by number (1-{len(response.slots)}), "
            f"or let me know if you'd prefer a different date."
        )
        
        # Convert slots to dict for serialization
        offered_slots = [{"start_time": s.start_time, "end_time": s.end_time} for s in response.slots]
        
        return Command(
            update={
                "messages": [
                    ToolMessage(content="Availability checked successfully", tool_call_id=tool_call_id),
                    AIMessage(content=message),
                ],
                "availability": response.model_dump(),
                "offered_slots": offered_slots,
                "current_step": "offer_slots",
            }
        )
        
    except Exception as e:
        logger.error(f"Availability check failed: {e}")
        return Command(
            update={
                "messages": [
                    ToolMessage(content=f"Error: {str(e)}", tool_call_id=tool_call_id),
                    AIMessage(content=f"Sorry, I couldn't check availability: {str(e)}"),
                ],
                "error_message": str(e),
                "current_step": "error",
            }
        )


@tool
async def create_booking(
    user_id: int,
    provider_id: int,
    service_id: int,
    start_time: str,  # HH:MM format
    end_time: str,    # HH:MM format
    preferred_date: str,  # YYYY-MM-DD
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[BookingConversationState, InjectedState],
) -> Command:
    """
    Create a booking appointment.
    
    Backend handles the actual booking creation via API.
    Updates state with booking confirmation.
    """
    logger.info(f"create_booking tool: user={user_id}, provider={provider_id}, service={service_id}")
    
    try:
        # Build datetime from selected slot and preferred date
        slot_date = date.fromisoformat(preferred_date)
        start_dt = datetime.combine(slot_date, time.fromisoformat(start_time)).replace(tzinfo=IST)
        end_dt = datetime.combine(slot_date, time.fromisoformat(end_time)).replace(tzinfo=IST)
        
        request = BookingRequest(
            user_id=user_id,
            provider_id=provider_id,
            service_id=service_id,
            start_time=start_dt,
            end_time=end_dt,
        )
        booking = await create_booking_backend(request)
        
        message = (
            f"Booking confirmed!\n\n"
            f"Appointment ID: {booking.appointment_id}\n"
            f"Date: {preferred_date}\n"
            f"Time: {start_time} - {end_time} (IST)\n"
            f"Status: {booking.status}"
        )
        
        return Command(
            update={
                "messages": [
                    ToolMessage(content="Booking created successfully", tool_call_id=tool_call_id),
                    AIMessage(content=message),
                ],
                "booking": booking.model_dump(),
                "current_step": "completed",
                "selected_slot": None,
            }
        )
        
    except Exception as e:
        logger.error(f"Booking failed: {e}")
        error_msg = str(e)
        if "no longer available" in error_msg.lower() or "409" in error_msg:
            # Slot taken - re-check availability
            return Command(
                update={
                    "messages": [
                        ToolMessage(content="Slot no longer available", tool_call_id=tool_call_id),
                        AIMessage(content="That slot was just booked by someone else. Let me check current availability..."),
                    ],
                    "selected_slot": None,
                    "current_step": "check_availability",
                }
            )
        return Command(
            update={
                "messages": [
                    ToolMessage(content=f"Error: {error_msg}", tool_call_id=tool_call_id),
                    AIMessage(content=f"Booking failed: {error_msg}"),
                ],
                "error_message": error_msg,
                "current_step": "error",
            }
        )


@tool
async def extract_booking_info(
    user_message: str,
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[BookingConversationState, InjectedState],
) -> Command:
    """
    Extract provider_id, service_id, and preferred_date from user's natural language message.
    
    Uses LLM-based extraction (handled by the chat_node LLM calling this tool).
    Updates state with extracted information.
    """
    logger.info(f"extract_booking_info tool: processing user message")
    
    # This tool is called by the LLM to extract info from the user's message
    # The LLM will pass the extracted values as parameters
    # We just update the state with what the LLM extracted
    
    update = {
        "pending_llm_call": False,
        "raw_user_messages": list(state.raw_user_messages) + [user_message],
    }
    
    # Keep only last 10 messages
    if len(update["raw_user_messages"]) > 10:
        update["raw_user_messages"] = update["raw_user_messages"][-10:]
    
    return Command(
        update={
            "messages": [ToolMessage(content="Booking info extracted", tool_call_id=tool_call_id)],
            **update,
        }
    )


@tool
async def select_slot(
    slot_index: int,
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[BookingConversationState, InjectedState],
) -> Command:
    """
    Handle user's slot selection by index (0-based).
    
    Updates state with selected_slot and moves to confirmation step.
    """
    logger.info(f"select_slot tool: slot_index={slot_index}")
    
    if not state.offered_slots:
        return Command(
            update={
                "messages": [
                    ToolMessage(content="No slots available", tool_call_id=tool_call_id),
                    AIMessage(content="No slots available to select. Please check availability first."),
                ],
                "current_step": "collect_info",
            }
        )
    
    if slot_index < 0 or slot_index >= len(state.offered_slots):
        return Command(
            update={
                "messages": [
                    ToolMessage(content="Invalid slot index", tool_call_id=tool_call_id),
                    AIMessage(content=f"Please select a valid slot (1-{len(state.offered_slots)})."),
                ],
                "current_step": "offer_slots",
            }
        )
    
    selected_slot = state.offered_slots[slot_index]
    assert state.preferred_date is not None, "preferred_date should be set"
    
    message = (
        f"You selected slot {slot_index + 1}: "
        f"{selected_slot['start_time']} - {selected_slot['end_time']} on {state.preferred_date}.\n\n"
        f"Confirm booking? (yes/no)"
    )
    
    return Command(
        update={
            "messages": [
                ToolMessage(content=f"Selected slot {slot_index + 1}", tool_call_id=tool_call_id),
                AIMessage(content=message),
            ],
            "selected_slot": selected_slot,
            "current_step": "await_confirmation",
        }
    )


@tool
async def confirm_booking(
    confirmed: bool,
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[BookingConversationState, InjectedState],
) -> Command:
    """
    Handle user's booking confirmation (yes/no).
    
    If confirmed=True, proceeds to create_booking tool.
    If confirmed=False, cancels and returns to slot selection.
    """
    logger.info(f"confirm_booking tool: confirmed={confirmed}")
    
    if confirmed:
        # Proceed to booking - the LLM will call create_booking next
        return Command(
            update={
                "messages": [ToolMessage(content="Booking confirmed by user", tool_call_id=tool_call_id)],
                "current_step": "book_appointment",
            }
        )
    else:
        # User declined - go back to slot selection
        return Command(
            update={
                "messages": [
                    ToolMessage(content="Booking declined by user", tool_call_id=tool_call_id),
                    AIMessage(content="No problem. Let me know if you'd like to book another time."),
                ],
                "selected_slot": None,
                "current_step": "offer_slots",
            }
        )


@tool
async def change_date(
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[BookingConversationState, InjectedState],
    new_date: Optional[str] = None,  # YYYY-MM-DD or None to just ask
) -> Command:
    """
    Handle user's request to change the date.
    
    Resets date-related state and asks for new date if not provided.
    """
    logger.info(f"change_date tool: new_date={new_date}")
    
    update = {
        "preferred_date": None,
        "offered_slots": [],
        "availability": None,
        "selected_slot": None,
        "current_step": "collect_info",
    }
    
    if new_date:
        try:
            update["preferred_date"] = date.fromisoformat(new_date)
        except ValueError:
            pass
    
    message = "Sure! What date would you prefer? (e.g., tomorrow, 2024-01-15, next Monday)"
    if new_date:
        message = f"Got it, checking availability for {new_date}..."
    
    return Command(
        update={
            "messages": [
                ToolMessage(content=f"Date change requested: {new_date or 'ask user'}", tool_call_id=tool_call_id),
                AIMessage(content=message),
            ],
            **update,
        }
    )


# List of all booking tools for the ToolNode
BOOKING_TOOLS = [
    check_availability,
    create_booking,
    extract_booking_info,
    select_slot,
    confirm_booking,
    change_date,
]