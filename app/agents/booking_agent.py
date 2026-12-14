"""
Booking Agent - Main agent for handling appointment operations using LangGraph.
"""
from datetime import date, datetime
from typing import Optional, Any
import re

from langchain_core.messages import HumanMessage, AIMessage

from app.agents import graph as graph_module
from app.agents.session_lock import session_turn_locks
from app.agents.state import BookingConversationState
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# A turn waits at most this long for the previous turn of the same call,
# then runs without the lock (see app/agents/session_lock.py).
TURN_LOCK_TIMEOUT_SECONDS = 20.0


def _serialize_datetime(obj: Any) -> Any:
    """Recursively convert datetime objects to ISO format strings."""
    if isinstance(obj, datetime):
        return obj.isoformat()
    elif isinstance(obj, date):
        return obj.isoformat()
    elif isinstance(obj, dict):
        return {k: _serialize_datetime(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_serialize_datetime(item) for item in obj]
    return obj


def _compute_step(state: BookingConversationState) -> str:
    """Compute the conversation step from state (not stored)."""
    if state.user_id is None:
        return "collect_user"
    if state.booking is not None:
        return "completed"
    if state.provider_id is None:
        return "choose_provider"
    if state.date is None:
        return "collect_date"
    if state.offered_slots and state.selected_slot is None:
        return "offer_slots"
    if state.selected_slot is not None:
        return "await_confirmation"
    return "completed"


def _limit_slots_in_response(text: str) -> str:
    """
    Limit slot listings in response to max 3 for voice.
    Finds numbered slot lines (1. X, 2. Y, etc.) and keeps only first 3.
    """
    lines = text.split('\n')
    slot_pattern = re.compile(r'^\d+\.\s+.+?(?:AM|PM|:\d{2})', re.MULTILINE)

    slot_count = 0
    other_lines = []

    for line in text.split('\n'):
        match = re.match(r'^(\d+)\.\s+.+?(?:AM|PM|:\d{2})', line.strip())
        if match:
            if slot_count < 3:
                # Keep first 3 slots, renumber if needed
                new_line = re.sub(r'^\d+\.', f'{slot_count + 1}.', line.strip())
                other_lines.append(new_line)
                slot_count += 1
            # Skip slots beyond 3
        else:
            other_lines.append(line)

    # If we removed slots, add a note
    total_slots = len([l for l in text.split('\n') if re.match(r'^\d+\.\s+.+?(?:AM|PM|:\d{2})', l.strip())])
    if slot_count > 0 and slot_count < total_slots:
        other_lines.append("(Additional slots available - ask for specific time)")

    return '\n'.join(other_lines)


class BookingAgent:
    """Main booking agent that handles appointment requests via an LLM-driven graph."""

    def __init__(self):
        self.logger = logger
        self.logger.info("BookingAgent initialized with LLM-driven LangGraph")

    @property
    def graph(self):
        """Get the compiled graph (lazy access to allow startup initialization)."""
        return graph_module.booking_graph

    async def chat(
        self,
        message: str,
        session_id: str,
        user_id: Optional[int] = None,
        provider_id: Optional[int] = None,
        service_id: Optional[int] = None,
        channel: str = "text",
    ) -> dict:
        """
        Process a user message and return the agent's response.

        Args:
            message: User's message
            session_id: Unique session identifier for conversation persistence
            user_id: Optional user ID (ignored in new flow)
            provider_id: Optional provider ID (ignored in new flow)
            service_id: Optional service ID (ignored in new flow)
            channel: Channel type - "text" or "voice"

        Returns:
            Dict with response message, available slots, booking info, and step status
        """
        # One turn at a time per session (voice and chat): the lock covers the
        # whole turn, from the first read of the session's state until the new
        # state is saved, so an overlapping message waits for this turn and
        # then sees its finished state. See app/agents/session_lock.py.
        async with session_turn_locks.hold(session_id, TURN_LOCK_TIMEOUT_SECONDS):
            # Log without message text or personal data
            self.logger.info(
                "Processing message for session %s...: message_len=%d, channel=%s",
                session_id[:8],
                len(message),
                channel,
            )

            config = {"configurable": {"thread_id": session_id}}

            # Get current state or create new
            try:
                current_state = await self.graph.aget_state(config)
                if current_state and current_state.values:
                    # Explicitly clear booking in the values dict before creating state
                    # This ensures the checkpointer merge doesn't restore old booking
                    values = dict(current_state.values)
                    values["booking"] = None
                    state = BookingConversationState(**values)
                    self.logger.info(
                        "Loaded existing state: turn=%d, user_id=%s, has_name=%s, has_phone=%s",
                        state.turn_count,
                        state.user_id,
                        state.user_name is not None,
                        state.user_phone is not None,
                    )
                else:
                    state = BookingConversationState()
                    self.logger.info("Created new state")
            except Exception as e:
                self.logger.warning("Failed to get state: %s", e)
                state = BookingConversationState()

            # Set channel at the start of EVERY turn
            state.channel = channel

            # Increment turn count once per incoming user message
            state.turn_count += 1

            # Remember the caller's last message (never logged)
            state.last_user_message = message

            # end_call is decided per turn (by chat_node), never carried over
            state.end_call = False

            # Add user message to state
            state.messages.append(HumanMessage(content=message))

            # Run the graph (handles the chat_node <-> tools loop internally)
            try:
                result = await self.graph.ainvoke(state, config=config)
            except Exception as e:
                self.logger.error("Graph execution failed: %s", e)
                error_msg = str(e).lower()
                # Re-raise LLM errors (rate limits, timeouts) so they become HTTP 503
                if any(
                    kw in error_msg
                    for kw in [
                        "429",
                        "rate limit",
                        "too many requests",
                        "timeout",
                        "timed out",
                    ]
                ):
                    raise
                # Re-raise other errors so they become proper HTTP errors (503/500)
                # instead of returning "Sorry..." as HTTP 200.
                raise

            final_state = BookingConversationState(**result)

            # Extract response from the last AI message
            response_text = ""
            for msg in reversed(final_state.messages):
                if isinstance(msg, AIMessage):
                    content = msg.content
                    if isinstance(content, str):
                        response_text = content
                    elif isinstance(content, list):
                        for item in content:
                            if isinstance(item, dict) and item.get("type") == "text":
                                response_text = item.get("text", "")
                                break
                    break

            # Limit slots in response for voice
            response_text = _limit_slots_in_response(response_text)

            # Booking is only present if created this turn (cleared at start)
            booking_created = final_state.booking is not None
            step = "completed" if booking_created else _compute_step(final_state)

            # Booking is already enriched by the tool; just pass it through
            booking_response = _serialize_datetime(final_state.booking) if booking_created else None

            result = {
                "response": response_text,
                "step": step,
                "slots": _serialize_datetime(final_state.offered_slots),
                "booking": booking_response,
                "selected_slot": _serialize_datetime(final_state.selected_slot)
                if final_state.selected_slot
                else None,
                "availability": _serialize_datetime(final_state.availability)
                if final_state.availability
                else None,
                "provider_id": final_state.provider_id,
                "service_id": final_state.service_id,
            }
            # Voice only: tells the worker to hang up after speaking this reply
            if channel == "voice":
                result["end_call"] = bool(final_state.end_call)
            return result


# Singleton instance
booking_agent = BookingAgent()