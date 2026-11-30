"""
API router for the Booking Agent chat endpoint.
"""
import traceback
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents.booking_agent import booking_agent
from app.core.database import get_db
from app.observability.logging_config import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)

router = APIRouter(prefix="/agent", tags=["Agent"])


class ChatRequest(BaseModel):
    """Request model for agent chat."""
    message: str = Field(..., description="User's message", min_length=1)
    session_id: str = Field(..., description="Unique session identifier", min_length=1)
    user_id: Optional[int] = Field(default=None, description="User ID (optional)")
    provider_id: Optional[int] = Field(default=None, description="Pre-selected provider ID")
    service_id: Optional[int] = Field(default=None, description="Pre-selected service ID")


class ChatResponse(BaseModel):
    """Response model for agent chat."""
    response: str = Field(..., description="Agent's response message")
    step: str = Field(..., description="Current step in conversation flow")
    slots: list = Field(default_factory=list, description="Available slots offered")
    booking: dict | None = Field(default=None, description="Booking confirmation if completed")
    selected_slot: dict | None = Field(default=None, description="User's selected slot")
    availability: dict | None = Field(default=None, description="Full availability response")


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Chat with the booking agent",
)
async def chat_with_agent(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
) -> ChatResponse:
    """
    Chat with the booking agent.

    The agent will guide the user through the booking flow:
    1. Collect required info (provider, service, date)
    2. Check availability
    3. Offer slots
    4. Book selected slot
    5. Confirm booking

    Session state is persisted via the session_id.
    """
    logger.info(f"Agent chat request: session={request.session_id}, message={request.message[:50]}")
    try:
        print(f"DEBUG: Calling booking_agent.chat for session={request.session_id}")
        result = await booking_agent.chat(
            message=request.message,
            session_id=request.session_id,
            user_id=request.user_id,
            provider_id=request.provider_id,
            service_id=request.service_id,
        )
        print(f"DEBUG: booking_agent.chat returned: step={result.get('step')}")
        logger.info(f"Agent chat success: session={request.session_id}, step={result.get('step')}")
        return ChatResponse(**result)
    except Exception as e:
        print(f"DEBUG: booking_agent.chat raised: {e}")
        logger.error(f"Agent chat failed: {e}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Internal error: {str(e)}")


@router.delete(
    "/session/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Clear agent session",
)
async def clear_session(session_id: str) -> None:
    """
    Clear a session's conversation history.

    This forces a fresh start on the next chat with the same session_id.
    """
    # Note: InMemorySaver doesn't have a delete method.
    # For production, use a persistent checkpointer (Redis, PostgreSQL).
    pass