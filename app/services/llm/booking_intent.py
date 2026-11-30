"""
LLM-powered booking intent processing service.

This service replaces the pure Python logic in nodes.py with LLM-based
structured output for each conversation step.
"""
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.core.config import get_settings
from app.prompts.booking import (
    COLLECT_INFO_PROMPT,
    CONFIRMATION_PROMPT,
    ERROR_RECOVERY_PROMPT,
    SLOT_SELECTION_PROMPT,
    SYSTEM_PROMPT,
    format_collected_info,
    format_conversation_history,
    format_slot_numbering,
    format_slots,
)
from app.schemas.llm import (
    BookingContext,
    BookingIntent,
    CollectedBookingInfo,
    ConfirmationIntent,
    LLMErrorResponse,
    SlotSelection,
)
from app.services.llm.client import get_llm_client


class BookingIntentService:
    """
    Service for processing user messages through LLM at each conversation step.

    Replaces regex/string matching with structured LLM output.
    """

    def __init__(self):
        self.client = get_llm_client()
        self.settings = get_settings()

    def _get_conversation_history(self, messages: List[Any], max_messages: int = 5) -> List[str]:
        """Extract recent conversation history as strings."""
        history = []
        for msg in messages[-max_messages:]:
            if isinstance(msg, HumanMessage):
                content = msg.content
                if isinstance(content, str):
                    history.append(f"User: {content}")
            elif isinstance(msg, AIMessage):
                content = msg.content
                if isinstance(content, str):
                    history.append(f"Assistant: {content[:200]}")  # Truncate long responses
        return history

    def _build_collected_info(self, state: Any) -> Dict[str, Any]:
        """Build collected info dict from state."""
        info = {}
        if state.provider_id is not None:
            info["provider_id"] = state.provider_id
        if state.service_id is not None:
            info["service_id"] = state.service_id
        if state.preferred_date is not None:
            info["preferred_date"] = state.preferred_date.isoformat() if hasattr(state.preferred_date, 'isoformat') else str(state.preferred_date)
        return info

    async def collect_info(self, state: Any, user_message: str) -> CollectedBookingInfo:
        """
        Extract booking information from user's free-text message.

        Replaces regex parsing in collect_info_node.
        """
        history = self._get_conversation_history(state.messages)
        collected_info = self._build_collected_info(state)
        today = date.today().isoformat()

        prompt = COLLECT_INFO_PROMPT.format(
            system_prompt=SYSTEM_PROMPT,
            current_step=state.current_step,
            collected_info=format_collected_info(collected_info),
            conversation_history=format_conversation_history(history),
            user_message=user_message,
            today=today,
        )

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        try:
            result = await self.client.ainvoke(messages, CollectedBookingInfo, operation="collect_info")
            return result
        except Exception as e:
            # Fallback to basic extraction on LLM failure
            return self._fallback_collect_info(user_message, collected_info)

    def _fallback_collect_info(self, user_message: str, collected_info: Dict) -> CollectedBookingInfo:
        """Fallback regex-based extraction when LLM fails."""
        import re

        provider_id = collected_info.get("provider_id")
        service_id = collected_info.get("service_id")
        preferred_date = collected_info.get("preferred_date")

        # Try to extract provider ID (e.g., "provider 1", "Dr. Smith")
        provider_match = re.search(r'provider\s+(\d+)', user_message, re.IGNORECASE)
        if provider_match:
            provider_id = int(provider_match.group(1))

        # Try to extract service ID
        service_match = re.search(r'service\s+(\d+)', user_message, re.IGNORECASE)
        if service_match:
            service_id = int(service_match.group(1))

        # Try to extract date (YYYY-MM-DD)
        date_match = re.search(r'\b(\d{4}-\d{2}-\d{2})\b', user_message)
        if date_match:
            try:
                preferred_date = date.fromisoformat(date_match.group(1))
            except ValueError:
                pass

        # Determine missing fields
        missing = []
        if provider_id is None:
            missing.append("provider")
        if service_id is None:
            missing.append("service")
        if preferred_date is None:
            missing.append("date")

        return CollectedBookingInfo(
            provider_id=provider_id,
            service_id=service_id,
            preferred_date=preferred_date,
            intent=BookingIntent.PROVIDE_INFO,
            confidence=0.5,
            missing_fields=missing,
        )

    async def select_slot(self, state: Any, user_message: str) -> SlotSelection:
        """
        Map user's natural language to a slot index.

        Replaces int(message) parsing in offer_slots_node.
        """
        history = self._get_conversation_history(state.messages)
        collected_info = self._build_collected_info(state)
        slots = state.offered_slots or []

        prompt = SLOT_SELECTION_PROMPT.format(
            system_prompt=SYSTEM_PROMPT,
            current_step=state.current_step,
            available_slots=format_slots(slots),
            collected_info=format_collected_info(collected_info),
            conversation_history=format_conversation_history(history),
            user_message=user_message,
            slot_numbering=format_slot_numbering(slots),
        )

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        try:
            result = await self.client.ainvoke(messages, SlotSelection, operation="select_slot")
            return result
        except Exception as e:
            return self._fallback_select_slot(user_message, slots)

    def _fallback_select_slot(self, user_message: str, slots: List[dict]) -> SlotSelection:
        """Fallback slot selection using regex."""
        import re

        # Try to parse slot number
        try:
            slot_index = int(user_message.strip()) - 1
            if 0 <= slot_index < len(slots):
                return SlotSelection(
                    slot_index=slot_index,
                    intent=BookingIntent.CONFIRM,
                    confidence=0.8,
                )
        except ValueError:
            pass

        # Check for "first", "second", etc.
        ordinal_map = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}
        for word, idx in ordinal_map.items():
            if word in user_message.lower() and idx < len(slots):
                return SlotSelection(
                    slot_index=idx,
                    intent=BookingIntent.CONFIRM,
                    confidence=0.7,
                )

        # Check for date change
        date_match = re.search(r'\b(\d{4}-\d{2}-\d{2})\b', user_message)
        wants_date_change = (
            date_match is not None
            or any(word in user_message.lower() for word in ["different", "other", "another", "date", "change"])
        )
        if wants_date_change:
            new_date = None
            if date_match:
                try:
                    new_date = date.fromisoformat(date_match.group(1))
                except ValueError:
                    pass
            return SlotSelection(
                slot_index=None,
                intent=BookingIntent.CHANGE_DATE,
                confidence=0.7,
                requested_date=new_date,
            )

        return SlotSelection(
            slot_index=None,
            intent=BookingIntent.UNKNOWN,
            confidence=0.3,
        )

    async def classify_confirmation(self, state: Any, user_message: str) -> ConfirmationIntent:
        """
        Classify user's confirmation response.

        Replaces string matching in await_confirmation_node.
        """
        history = self._get_conversation_history(state.messages)
        collected_info = self._build_collected_info(state)
        selected_slot = state.selected_slot or {}

        prompt = CONFIRMATION_PROMPT.format(
            system_prompt=SYSTEM_PROMPT,
            current_step=state.current_step,
            selected_slot=f"{selected_slot.get('start_time', '?')} - {selected_slot.get('end_time', '?')}",
            collected_info=format_collected_info(collected_info),
            conversation_history=format_conversation_history(history),
            user_message=user_message,
        )

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        try:
            result = await self.client.ainvoke(messages, ConfirmationIntent, operation="classify_confirmation")
            return result
        except Exception as e:
            return self._fallback_classify_confirmation(user_message)

    def _fallback_classify_confirmation(self, user_message: str) -> ConfirmationIntent:
        """Fallback confirmation classification."""
        msg_lower = user_message.lower().strip()

        if msg_lower in ("yes", "y", "confirm", "book it", "book", "sure", "ok", "okay", "please"):
            return ConfirmationIntent(intent=BookingIntent.CONFIRM, confidence=0.9)
        elif msg_lower in ("no", "n", "cancel", "don't", "nope", "never mind"):
            return ConfirmationIntent(intent=BookingIntent.REJECT, confidence=0.9)
        elif any(word in msg_lower for word in ["different date", "change date", "another date", "other date", "reschedule", "change the date"]):
            return ConfirmationIntent(intent=BookingIntent.CHANGE_DATE, confidence=0.7)
        elif any(word in msg_lower for word in ["different provider", "change provider", "another provider"]):
            return ConfirmationIntent(intent=BookingIntent.CHANGE_PROVIDER, confidence=0.7)
        elif any(word in msg_lower for word in ["different service", "change service", "another service"]):
            return ConfirmationIntent(intent=BookingIntent.CHANGE_SERVICE, confidence=0.7)
        else:
            return ConfirmationIntent(intent=BookingIntent.UNKNOWN, confidence=0.3)

    async def generate_error_response(
        self,
        error: Exception,
        current_step: str,
        collected_info: Dict[str, Any],
    ) -> LLMErrorResponse:
        """
        Generate a contextual error response using LLM.

        Replaces hardcoded error messages.
        """
        prompt = ERROR_RECOVERY_PROMPT.format(
            system_prompt=SYSTEM_PROMPT,
            error_details=str(error),
            current_step=current_step,
            collected_info=format_collected_info(collected_info),
        )

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        try:
            result = await self.client.ainvoke(messages, LLMErrorResponse, operation="error_recovery")
            return result
        except Exception:
            return LLMErrorResponse(
                error_message="Sorry, something went wrong. Please try again.",
                suggested_action="Please repeat your request or start over.",
                should_retry=True,
            )


# Global service instance
_intent_service: Optional[BookingIntentService] = None


def get_booking_intent_service() -> BookingIntentService:
    """Get or create the global booking intent service instance."""
    global _intent_service
    if _intent_service is None:
        _intent_service = BookingIntentService()
    return _intent_service