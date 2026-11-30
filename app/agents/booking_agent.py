"""
Booking Agent - Main agent for handling appointment operations using LangGraph.
"""
from datetime import date, datetime
from typing import Optional, Union, Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from app.agents import graph as graph_module
from app.agents.state import BookingConversationState
from app.observability.logging_config import get_logger
from app.schemas.booking import AvailabilityRequest, AvailabilityResponse, BookingRequest, BookingResponse, TimeSlot

logger = get_logger(__name__)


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


class BookingAgent:
    """Main booking agent that handles user requests for appointments via LangGraph."""

    def __init__(self):
        self.logger = logger
        self.logger.info("BookingAgent initialized with LangGraph")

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
    ) -> dict:
        """
        Process a user message and return the agent's response.

        Args:
            message: User's message
            session_id: Unique session identifier for conversation persistence
            user_id: Optional user ID (if authenticated)
            provider_id: Optional provider ID (if pre-selected)
            service_id: Optional service ID (if pre-selected)

        Returns:
            Dict with response message, available slots, booking info, and step status
        """
        self.logger.info(f"Processing message for session {session_id}: {message[:100]}")

        # Create config with session ID for checkpointer
        config = {"configurable": {"thread_id": session_id}}

        # Get current state or create new
        try:
            current_state = await self.graph.aget_state(config)
            if current_state and current_state.values:
                state = BookingConversationState(**current_state.values)
            else:
                state = BookingConversationState()
        except Exception:
            state = BookingConversationState()

        # Update state with any provided context
        if user_id is not None:
            state.user_id = user_id
        if provider_id is not None:
            state.provider_id = provider_id
        if service_id is not None:
            state.service_id = service_id

        # Add user message to state
        state.messages.append(HumanMessage(content=message))

        # Parse message for structured info (date, time, slot number)
        state = self._parse_user_input(state, message)

        # Run the graph
        try:
            result = await self.graph.ainvoke(state, config=config)
            final_state = BookingConversationState(**result)
        except Exception as e:
            self.logger.error(f"Graph execution failed: {e}")
            return {
                "response": f"Sorry, I encountered an error: {str(e)}",
                "step": "error",
                "slots": [],
                "booking": None,
            }

        # Extract response from the last AI message
        response_text = ""
        for msg in reversed(final_state.messages):
            if msg.__class__.__name__ == "AIMessage":
                content = msg.content
                if isinstance(content, str):
                    response_text = content
                elif isinstance(content, list):
                    # Handle list content (e.g., [{"type": "text", "text": "..."}])
                    for item in content:
                        if isinstance(item, dict) and item.get("type") == "text":
                            response_text = item.get("text", "")
                            break
                break

        return {
            "response": response_text,
            "step": final_state.current_step,
            "slots": _serialize_datetime(final_state.offered_slots),
            "booking": _serialize_datetime(final_state.booking) if final_state.booking else None,
            "selected_slot": _serialize_datetime(final_state.selected_slot) if final_state.selected_slot else None,
            "availability": _serialize_datetime(final_state.availability) if final_state.availability else None,
        }

    def _parse_user_input(self, state: BookingConversationState, message: str) -> BookingConversationState:
        """
        Parse user message for structured information.

        Extracts: date (YYYY-MM-DD), time (HH:MM), slot number, provider/service IDs.
        """
        import re

        msg_lower = message.lower().strip()

        # Try to parse date (YYYY-MM-DD)
        date_match = re.search(r'\b(\d{4}-\d{2}-\d{2})\b', message)
        if date_match:
            try:
                state.preferred_date = date.fromisoformat(date_match.group(1))
            except ValueError:
                pass

        # Try to parse time (HH:MM)
        time_match = re.search(r'\b(\d{1,2}:\d{2})\b', message)
        if time_match:
            state.preferred_time = time_match.group(1)

        # Try to parse provider ID
        provider_match = re.search(r'\bprovider\s+(\d+)\b', msg_lower)
        if provider_match:
            state.provider_id = int(provider_match.group(1))

        # Try to parse service ID
        service_match = re.search(r'\bservice\s+(\d+)\b', msg_lower)
        if service_match:
            state.service_id = int(service_match.group(1))

        # Try to parse user ID
        user_match = re.search(r'\buser\s+(\d+)\b', msg_lower)
        if user_match:
            state.user_id = int(user_match.group(1))

        return state


# Singleton instance
booking_agent = BookingAgent()