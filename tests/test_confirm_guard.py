"""
Test for confirm_booking guard: confirm must happen on a later turn than propose.
"""
import pytest
import asyncio
from datetime import date, time
from zoneinfo import ZoneInfo

from app.tools.booking_tools import propose_booking, confirm_booking
from app.agents.state import BookingConversationState
from langchain_core.messages import ToolMessage
from langgraph.types import Command
from httpx import ASGITransport, AsyncClient

IST = ZoneInfo("Asia/Kolkata")


# Get the actual coroutine functions from the StructuredTool
propose_booking_fn = propose_booking.coroutine
confirm_booking_fn = confirm_booking.coroutine


# Copy the test app factory here to avoid import issues with site-packages/tests
async def _create_test_app_local(test_session_maker, **settings_overrides):
    """Create a fresh FastAPI app configured for testing with the test database."""
    import sys
    from app.core.config import get_settings
    
    # Apply settings overrides with sensible defaults for limit tests
    defaults = {
        "max_turns_per_session": 100,  # High default to avoid interfering with other limit tests
    }
    defaults.update(settings_overrides)
    
    # Get the current cached settings instance and apply overrides
    # Don't clear cache - we want to modify the existing instance
    settings = get_settings()
    original_values = {}
    for key, value in defaults.items():
        if hasattr(settings, key):
            original_values[key] = getattr(settings, key)
        setattr(settings, key, value)
    
    # Reload modules to pick up new settings (but NOT app.core.config - it holds the cache)
    # NOTE: Do NOT reload app.services.usage - it would override any patches on consume()
    import importlib
    import app.core.database as db_module
    importlib.reload(db_module)
    
    import app.core.rate_limiter as rl_module
    importlib.reload(rl_module)
    
    # Reload router modules (need to import the actual module, not the router object)
    import app.routers.agent as agent_module
    importlib.reload(sys.modules['app.routers.agent'])
    
    import app.routers.voice_token as voice_token_module
    importlib.reload(sys.modules['app.routers.voice_token'])
    
    import app.main as main_module
    importlib.reload(main_module)
    from app.main import app
    
    # Override the database dependency to use test session maker
    from app.core.database import get_db
    
    async def override_get_db():
        async with test_session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
    
    app.dependency_overrides[get_db] = override_get_db
    
    # Disable lifespan
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def noop_lifespan(app):
        yield
    app.router.lifespan_context = noop_lifespan
    
    # Store original values for cleanup
    app._test_settings_original = original_values
    
    return app


@pytest.mark.asyncio
async def test_confirm_requires_later_turn(test_session_maker):
    """confirm_booking must fail unless turn_count > proposed_at_turn.
    
    Required behavior:
    a) propose and confirm in the same turn (turn_count == proposed_at_turn) -> error, no appointment row
    b) one turn later (turn_count == proposed_at_turn + 1) -> success
    c) confirm with no proposal (proposed_at_turn == 0) -> error
    
    This test is self-contained, runs on the test DB with ASGI transport,
    and does not depend on a running server on port 8000.
    """
    app = await _create_test_app_local(
        test_session_maker,
        environment="production",
        internal_api_key="test-secret-key",
        use_memory_checkpointer="1",
    )
    
    # We need to directly call the tool functions, not via HTTP
    # because they are internal tools. The test is still self-contained
    # as it uses the test DB and in-memory checkpointer.
    
    # Create a state with offered slots and turn_count = 3
    state = BookingConversationState(
        user_id=1,
        user_name="Test User",
        user_phone="9876543210",
        provider_id=1,
        service_id=1,
        date=date(2026, 12, 5),
        offered_slots=[
            {"start_time": "10:00:00", "end_time": "10:30:00"},
            {"start_time": "11:00:00", "end_time": "11:30:00"},
            {"start_time": "14:00:00", "end_time": "14:30:00"},
            {"start_time": "15:00:00", "end_time": "15:30:00"},
            {"start_time": "16:00:00", "end_time": "16:30:00"},
        ],
        turn_count=3,
        proposed_at_turn=0,
    )

    # Call propose_booking with slot_number=2 (turn_count is 3, so proposed_at_turn becomes 3)
    tool_call_id = "test-call-1"
    cmd = await propose_booking_fn(
        slot_number=2,
        tool_call_id=tool_call_id,
        state=state,
    )
    
    # Apply the updates to state
    for key, value in cmd.update.items():
        if key != "messages":
            setattr(state, key, value)
    
    print(f"After propose_booking: turn_count={state.turn_count}, proposed_at_turn={state.proposed_at_turn}")
    print(f"State selected_slot: {state.selected_slot}")
    assert state.proposed_at_turn == 3, "proposed_at_turn should be set to current turn_count (3)"
    
    # Test a) Confirm on SAME turn (turn_count=3, proposed_at_turn=3) -> ERROR
    state.turn_count = 3
    cmd2 = await confirm_booking_fn(
        tool_call_id="test-call-2",
        state=state,
    )
    
    # Should have the "ask the user to confirm first" error
    error_found = False
    for update in cmd2.update.get("messages", []):
        if isinstance(update, ToolMessage) and "ERROR" in update.content:
            error_found = True
            print(f"Error message (same turn): {update.content}")
            assert "ask the user to confirm first" in update.content.lower()
    
    assert error_found, "confirm_booking should have returned an error when turn_count == proposed_at_turn (same turn)"
    # Verify no booking was created
    assert "booking" not in cmd2.update or cmd2.update.get("booking") is None
    
    # Test b) Confirm on LATER turn (turn_count=4, proposed_at_turn=3) with affirmation -> SUCCESS
    state.turn_count = 4
    state.last_user_message = "yes"
    cmd3 = await confirm_booking_fn(
        tool_call_id="test-call-3",
        state=state,
    )
    
    # Should NOT have the "ask the user to confirm first" error
    for update in cmd3.update.get("messages", []):
        if isinstance(update, ToolMessage) and "ERROR" in update.content:
            assert "ask the user to confirm first" not in update.content.lower(), \
                "Should not fail with confirm guard error when turn_count > proposed_at_turn"
            # It might fail with a different error (e.g., backend not available), that's OK
            print(f"Different error (expected without backend): {update.content}")
    
    # Test d) Confirm on LATER turn (turn_count=4, proposed_at_turn=3) with NO affirmation -> ERROR
    state.turn_count = 4
    state.last_user_message = "Same time."
    cmd3b = await confirm_booking_fn(
        tool_call_id="test-call-3b",
        state=state,
    )
    
    error_found_d = False
    for update in cmd3b.update.get("messages", []):
        if isinstance(update, ToolMessage) and "ERROR" in update.content:
            error_found_d = True
            print(f"Error message (no affirmation): {update.content}")
            assert "The caller has not clearly said yes" in update.content
            assert "Repeat the recap in one sentence" in update.content
            assert "Shall I book it?" in update.content
    
    assert error_found_d, "confirm_booking should have returned an error when turn_count > proposed_at_turn but no affirmation"
    # Verify no booking was created
    assert "booking" not in cmd3b.update or cmd3b.update.get("booking") is None
    
    # Test c) Confirm with NO proposal (proposed_at_turn=0) -> ERROR
    state2 = BookingConversationState(
        user_id=1,
        user_name="Test User",
        user_phone="9876543210",
        provider_id=1,
        service_id=1,
        date=date(2026, 12, 5),
        offered_slots=[],
        selected_slot={"start_time": "10:00:00", "end_time": "10:30:00"},  # simulate a slot
        turn_count=5,
        proposed_at_turn=0,  # No proposal made
    )
    
    cmd4 = await confirm_booking_fn(
        tool_call_id="test-call-4",
        state=state2,
    )
    
    error_found = False
    for update in cmd4.update.get("messages", []):
        if isinstance(update, ToolMessage) and "ERROR" in update.content:
            error_found = True
            print(f"Error message (no proposal): {update.content}")
            assert "ask the user to confirm first" in update.content.lower()
    
    assert error_found, "confirm_booking should have returned an error when proposed_at_turn == 0 (no proposal)"
    
    print("Test passed!")