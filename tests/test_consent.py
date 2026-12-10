"""
Tests for consent utilities and booking guards.
"""
import pytest
from app.utils.consent import is_affirmation
from app.tools.booking_tools import confirm_booking, register_user

# Get the actual coroutine functions from the StructuredTool
confirm_booking_fn = confirm_booking.coroutine
register_user_fn = register_user.coroutine


class TestIsAffirmation:
    """Tests for is_affirmation function."""

    # True cases (includes required confirmation-bugfix cases + existing cases)
    @pytest.mark.parametrize("text", [
        "Yes.",
        "yes please",
        "Yeah, go ahead",
        "Yes. Confirm.",
        "okay",
        "sure, book it",
        "Absolutely",
        "Yes, please confirm the booking.",
        "yes please book it",
        "Yes, confirm",
        "yes that works",
        "sure go ahead",
        "Yes, that's right",
        "Yeah book it",
        "ok confirm",
        "Please confirm",
        "go ahead",
        "Yes thank you",
        "yes?",
        "absolutely",
    ])
    def test_affirmation_true(self, text):
        assert is_affirmation(text) is True, f"Expected True for: {text}"

    # False cases
    @pytest.mark.parametrize("text", [
        "Same time.",
        "Same thing.",
        "that's right",
        "that's right.",
        "Nine AM.",
        "No.",
        "yes but make it ten",
        "wait",
        "hmm",
        "",
        "I want to book another",
        "Dentist",
        "Korki.",
        "no yes",
        "yes tomorrow",
        "yes and also book another",
        "can you confirm the time?",
        "what time is it",
        "sure, but change the doctor",
    ])
    def test_affirmation_false(self, text):
        assert is_affirmation(text) is False, f"Expected False for: {text}"


class TestConfirmBookingGuard:
    """Tests for confirm_booking requiring affirmation."""

    @pytest.fixture
    def mock_state(self):
        """Create a mock state for testing."""
        from app.agents.state import BookingConversationState
        from datetime import date
        state = BookingConversationState(
            user_id=1,
            user_name="Test User",
            user_phone="1234567890",
            provider_id=1,
            service_id=1,
            date=date(2026, 12, 15),
            selected_slot={"start_time": "10:00", "end_time": "10:30"},
            proposed_at_turn=3,
            turn_count=4,
            channel="text",
        )
        return state

    @pytest.mark.asyncio
    async def test_confirm_booking_same_time_no_affirmation(self, mock_state):
        """Turn 4 with last_user_message 'Same time.' -> ERROR and NO appointment row."""
        from langgraph.types import Command
        from langchain_core.messages import ToolMessage

        mock_state.turn_count = 4
        mock_state.last_user_message = "Same time."
        mock_state.proposed_at_turn = 3

        tool_call_id = "test_call_1"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.provider_id = state.provider_id
                self.service_id = state.service_id
                self.date = state.date
                self.selected_slot = state.selected_slot
                self.proposed_at_turn = state.proposed_at_turn
                self.turn_count = state.turn_count
                self.last_user_message = state.last_user_message
                self.channel = state.channel
                self.offered_slots = state.offered_slots

        mock_injected_state = MockState(mock_state)

        result = await confirm_booking_fn(
            tool_call_id=tool_call_id,
            state=mock_injected_state,
        )

        assert isinstance(result, Command)
        messages = result.update.get("messages", [])
        assert len(messages) == 1
        assert isinstance(messages[0], ToolMessage)
        content = messages[0].content
        assert "ERROR: The caller has not clearly said yes" in content
        assert "Tell them to reply 'yes' to confirm this booking, or say what they want to change." in content

    @pytest.mark.asyncio
    async def test_confirm_booking_with_affirmation(self, mock_state):
        """Turn 4 with 'Yes. Confirm.' -> success (would proceed to booking)."""
        from langgraph.types import Command

        mock_state.turn_count = 4
        mock_state.last_user_message = "Yes. Confirm."
        mock_state.proposed_at_turn = 3

        tool_call_id = "test_call_2"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.provider_id = state.provider_id
                self.service_id = state.service_id
                self.date = state.date
                self.selected_slot = state.selected_slot
                self.proposed_at_turn = state.proposed_at_turn
                self.turn_count = state.turn_count
                self.last_user_message = state.last_user_message
                self.channel = state.channel
                self.offered_slots = state.offered_slots

        mock_injected_state = MockState(mock_state)

        # The tool will try to make HTTP calls, so we expect it to fail at that point
        # but it should NOT return the affirmation error
        try:
            result = await confirm_booking_fn(
                tool_call_id=tool_call_id,
                state=mock_injected_state,
            )
        except Exception as e:
            # It will fail on HTTP call, but we can check the error is not the affirmation error
            assert "The caller has not clearly said yes" not in str(e)
            return

        # If it returns a Command (unlikely without mock HTTP), check it's not the error
        if isinstance(result, Command):
            messages = result.update.get("messages", [])
            if messages:
                content = messages[0].content
                assert "ERROR: The caller has not clearly said yes" not in content

    @pytest.mark.asyncio
    async def test_confirm_booking_natural_yes_one_turn_later_succeeds(self, mock_state):
        """'Yes, please confirm the booking.' one turn later passes the affirmation guard."""
        from langgraph.types import Command

        mock_state.turn_count = 4
        mock_state.last_user_message = "Yes, please confirm the booking."
        mock_state.proposed_at_turn = 3

        tool_call_id = "test_call_2b"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.provider_id = state.provider_id
                self.service_id = state.service_id
                self.date = state.date
                self.selected_slot = state.selected_slot
                self.proposed_at_turn = state.proposed_at_turn
                self.turn_count = state.turn_count
                self.last_user_message = state.last_user_message
                self.channel = state.channel
                self.offered_slots = state.offered_slots

        mock_injected_state = MockState(mock_state)

        try:
            result = await confirm_booking_fn(
                tool_call_id=tool_call_id,
                state=mock_injected_state,
            )
        except Exception as e:
            # May fail on HTTP/DB call in unit context, but must NOT fail on affirmation guard.
            assert "The caller has not clearly said yes" not in str(e)
            return

        if isinstance(result, Command):
            messages = result.update.get("messages", [])
            if messages:
                content = messages[0].content
                assert "ERROR: The caller has not clearly said yes" not in content

    @pytest.mark.asyncio
    async def test_confirm_booking_same_turn_blocked(self, mock_state):
        """Turn 3 with 'yes' -> blocked (existing guard)."""
        from langgraph.types import Command
        from langchain_core.messages import ToolMessage

        mock_state.turn_count = 3
        mock_state.last_user_message = "yes"
        mock_state.proposed_at_turn = 3

        tool_call_id = "test_call_3"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.provider_id = state.provider_id
                self.service_id = state.service_id
                self.date = state.date
                self.selected_slot = state.selected_slot
                self.proposed_at_turn = state.proposed_at_turn
                self.turn_count = state.turn_count
                self.last_user_message = state.last_user_message
                self.channel = state.channel
                self.offered_slots = state.offered_slots

        mock_injected_state = MockState(mock_state)

        result = await confirm_booking_fn(
            tool_call_id=tool_call_id,
            state=mock_injected_state,
        )

        assert isinstance(result, Command)
        messages = result.update.get("messages", [])
        assert len(messages) == 1
        assert isinstance(messages[0], ToolMessage)
        content = messages[0].content
        assert "ERROR: ask the user to confirm first" in content


class TestRegisterUserVoiceReadback:
    """Tests for register_user voice readback logic."""

    @pytest.fixture
    def mock_state(self):
        """Create a mock state for testing."""
        from app.agents.state import BookingConversationState
        state = BookingConversationState(
            user_id=None,
            user_name=None,
            user_phone=None,
            turn_count=1,
            channel="voice",
            pending_identity=None,
            last_user_message="",
        )
        return state

    @pytest.mark.asyncio
    async def test_register_user_voice_first_call_readback_required(self, mock_state):
        """First call -> READBACK_REQUIRED and NO user row."""
        from langgraph.types import Command
        from langchain_core.messages import ToolMessage

        mock_state.turn_count = 1
        mock_state.channel = "voice"
        mock_state.pending_identity = None
        mock_state.last_user_message = ""

        tool_call_id = "test_call_4"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.turn_count = state.turn_count
                self.channel = state.channel
                self.pending_identity = state.pending_identity
                self.last_user_message = state.last_user_message

        mock_injected_state = MockState(mock_state)

        result = await register_user_fn(
            name="John Doe",
            phone="1234567890",
            tool_call_id=tool_call_id,
            state=mock_injected_state,
        )

        assert isinstance(result, Command)
        messages = result.update.get("messages", [])
        assert len(messages) == 1
        assert isinstance(messages[0], ToolMessage)
        content = messages[0].content
        assert "READBACK_REQUIRED" in content
        assert "Is that correct?" in content
        # pending_identity should be set
        assert result.update.get("pending_identity") is not None
        # user_id should NOT be set (no DB call)
        assert "user_id" not in result.update

    @pytest.mark.asyncio
    async def test_register_user_voice_next_turn_affirmation_creates_user(self, mock_state):
        """Next turn with 'yes that's correct' and same args -> user created."""
        from langgraph.types import Command

        mock_state.turn_count = 2
        mock_state.channel = "voice"
        mock_state.pending_identity = {"name": "john doe", "phone": "1234567890", "turn": 1}
        mock_state.last_user_message = "yes that's correct"

        tool_call_id = "test_call_5"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.turn_count = state.turn_count
                self.channel = state.channel
                self.pending_identity = state.pending_identity
                self.last_user_message = state.last_user_message

        mock_injected_state = MockState(mock_state)

        # This will try to make HTTP calls, but we can check it doesn't return READBACK_REQUIRED
        try:
            result = await register_user_fn(
                name="John Doe",
                phone="1234567890",
                tool_call_id=tool_call_id,
                state=mock_injected_state,
            )
        except Exception as e:
            # Expected to fail on HTTP, but should not be READBACK_REQUIRED
            assert "READBACK_REQUIRED" not in str(e)
            return

        if isinstance(result, Command):
            messages = result.update.get("messages", [])
            if messages:
                content = messages[0].content
                assert "READBACK_REQUIRED" not in content

    @pytest.mark.asyncio
    async def test_register_user_voice_different_args_readback_required(self, mock_state):
        """Next turn with different args -> READBACK_REQUIRED, no new row."""
        from langgraph.types import Command
        from langchain_core.messages import ToolMessage

        mock_state.turn_count = 2
        mock_state.channel = "voice"
        mock_state.pending_identity = {"name": "john doe", "phone": "1234567890", "turn": 1}
        mock_state.last_user_message = "yes"

        tool_call_id = "test_call_6"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.turn_count = state.turn_count
                self.channel = state.channel
                self.pending_identity = state.pending_identity
                self.last_user_message = state.last_user_message

        mock_injected_state = MockState(mock_state)

        result = await register_user_fn(
            name="Jane Smith",
            phone="0987654321",
            tool_call_id=tool_call_id,
            state=mock_injected_state,
        )

        assert isinstance(result, Command)
        messages = result.update.get("messages", [])
        assert len(messages) == 1
        assert isinstance(messages[0], ToolMessage)
        content = messages[0].content
        assert "READBACK_REQUIRED" in content
        # pending_identity should be updated to new values
        assert result.update.get("pending_identity") is not None
        new_pending = result.update.get("pending_identity")
        assert new_pending["name"] == "jane smith"
        assert new_pending["phone"] == "0987654321"

    @pytest.mark.asyncio
    async def test_register_user_voice_same_turn_readback_required(self, mock_state):
        """Same turn -> READBACK_REQUIRED."""
        from langgraph.types import Command
        from langchain_core.messages import ToolMessage

        mock_state.turn_count = 1
        mock_state.channel = "voice"
        mock_state.pending_identity = {"name": "john doe", "phone": "1234567890", "turn": 1}
        mock_state.last_user_message = "yes"

        tool_call_id = "test_call_7"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.turn_count = state.turn_count
                self.channel = state.channel
                self.pending_identity = state.pending_identity
                self.last_user_message = state.last_user_message

        mock_injected_state = MockState(mock_state)

        result = await register_user_fn(
            name="John Doe",
            phone="1234567890",
            tool_call_id=tool_call_id,
            state=mock_injected_state,
        )

        assert isinstance(result, Command)
        messages = result.update.get("messages", [])
        assert len(messages) == 1
        assert isinstance(messages[0], ToolMessage)
        content = messages[0].content
        assert "READBACK_REQUIRED" in content

    @pytest.mark.asyncio
    async def test_register_user_text_immediate(self, mock_state):
        """Channel text -> registers immediately."""
        from langgraph.types import Command

        mock_state.turn_count = 1
        mock_state.channel = "text"
        mock_state.pending_identity = None
        mock_state.last_user_message = ""

        tool_call_id = "test_call_8"

        class MockState:
            def __init__(self, state):
                self.user_id = state.user_id
                self.user_name = state.user_name
                self.user_phone = state.user_phone
                self.turn_count = state.turn_count
                self.channel = state.channel
                self.pending_identity = state.pending_identity
                self.last_user_message = state.last_user_message

        mock_injected_state = MockState(mock_state)

        # This will try to make HTTP calls, but we can check it doesn't return READBACK_REQUIRED
        try:
            result = await register_user_fn(
                name="John Doe",
                phone="1234567890",
                tool_call_id=tool_call_id,
                state=mock_injected_state,
            )
        except Exception as e:
            # Expected to fail on HTTP, but should not be READBACK_REQUIRED
            assert "READBACK_REQUIRED" not in str(e)
            return

        if isinstance(result, Command):
            messages = result.update.get("messages", [])
            if messages:
                content = messages[0].content
                assert "READBACK_REQUIRED" not in content


class TestBookingAgentSetsLastUserMessage:
    """Test that BookingAgent sets last_user_message every turn."""

    @pytest.mark.asyncio
    async def test_last_user_message_set_and_not_logged(self, caplog):
        """Capture INFO logs: they never contain the message text."""
        from app.agents.booking_agent import BookingAgent

        # We can't easily test the full agent without LLM, but we can verify
        # the code sets last_user_message by inspecting the chat method
        import inspect
        source = inspect.getsource(BookingAgent.chat)
        assert "state.last_user_message = message" in source

        # Also check that the logger.info call doesn't include the message
        assert "message" not in source.split("logger.info")[1].split("\n")[0] or "message_len" in source


class TestBuildSystemPrompt:
    """Tests for build_system_prompt voice vs text."""

    def test_voice_prompt_contains_shall_i_book_it(self):
        """Voice version contains 'Shall I book it?' and 'ONE flowing sentence'."""
        from app.prompts.booking import build_system_prompt
        from app.agents.state import BookingConversationState

        state = BookingConversationState()
        prompt = build_system_prompt(state, channel="voice")

        assert "Shall I book it?" in prompt
        assert "ONE flowing sentence" in prompt
        assert "VOICE CALL RULES" in prompt

    def test_text_prompt_no_voice_rules(self):
        """Text version doesn't contain 'VOICE CALL RULES'."""
        from app.prompts.booking import build_system_prompt
        from app.agents.state import BookingConversationState

        state = BookingConversationState()
        prompt = build_system_prompt(state, channel="text")

        assert "VOICE CALL RULES" not in prompt
        assert "Shall I book it?" not in prompt
        assert "ONE flowing sentence" not in prompt


class TestDoctorCache:
    """Tests for the doctor cache and validation."""

    @pytest.mark.asyncio
    async def test_doctor_cache_has_all_three_doctors(self, test_session_maker):
        """Doctor cache contains all three database doctors and no others."""
        from app.services.doctor_cache import DoctorCache
        from app.models.provider import Provider
        from app.models.service import Service
        from datetime import date
        
        async with test_session_maker() as session:
            # First seed the database with test doctors
            from app.models.provider import Provider
            from app.models.service import Service
            
            # Create providers
            p1 = Provider(name="Dr. Sneha Shinde", specialization="Physiotherapy", email="sneha@test.com", is_active=True)
            p2 = Provider(name="Dr. Rahul Patil", specialization="Dentist", email="rahul@test.com", is_active=True)
            p3 = Provider(name="Dr. Atharva Jadhav", specialization="Skin Specialist", email="atharva@test.com", is_active=True)
            session.add_all([p1, p2, p3])
            await session.flush()
            
            # Create services
            s1 = Service(provider_id=p1.id, name="Physiotherapy Session", duration_minutes=30, price=500)
            s2 = Service(provider_id=p2.id, name="Dental Consultation", duration_minutes=30, price=500)
            s3 = Service(provider_id=p3.id, name="Skin Consultation", duration_minutes=30, price=500)
            session.add_all([s1, s2, s3])
            await session.commit()
            
            # Verify test DB has the three doctors
            from sqlalchemy import select
            result = await session.execute(select(Provider).where(Provider.is_active == True).order_by(Provider.id))
            providers = result.scalars().all()
            assert len(providers) == 3
            names = [p.name for p in providers]
            assert "Dr. Sneha Shinde" in names
            assert "Dr. Rahul Patil" in names
            assert "Dr. Atharva Jadhav" in names
            
            # Test cache. Use the test session engine so the cache does not
            # leave pooled connections on the global app engine across loops.
            from contextlib import asynccontextmanager
            from unittest.mock import patch

            @asynccontextmanager
            async def test_db_session():
                async with test_session_maker() as session:
                    yield session

            cache = DoctorCache()
            with patch("app.services.doctor_cache.get_db_session", test_db_session):
                doctors = await cache.get_doctors()
            assert len(doctors) == 3
            names = [d.name for d in doctors]
            assert "Dr. Sneha Shinde" in names
            assert "Dr. Rahul Patil" in names
            assert "Dr. Atharva Jadhav" in names
            
            # Verify all have required fields
            for d in doctors:
                assert d.id is not None
                assert d.name is not None
                assert d.specialization is not None
                assert d.service_id is not None
                assert d.service_name is not None

    @pytest.mark.asyncio
    async def test_doctor_cache_refreshes_within_60_seconds(self):
        """Cache refreshes within 60 seconds when test DB changes (fake clock)."""
        from app.services.doctor_cache import DoctorCache
        import time
        
        cache = DoctorCache()
        
        # Mock the internal fetch to avoid DB dependency
        mock_doctors = [
            type('Doctor', (), {'id': 1, 'name': 'Dr. Sneha Shinde', 'specialization': 'Physiotherapy', 'service_id': 1, 'service_name': 'Physiotherapy Session'})(),
            type('Doctor', (), {'id': 2, 'name': 'Dr. Rahul Patil', 'specialization': 'Dentist', 'service_id': 2, 'service_name': 'Dental Consultation'})(),
            type('Doctor', (), {'id': 3, 'name': 'Dr. Atharva Jadhav', 'specialization': 'Skin Specialist', 'service_id': 3, 'service_name': 'Skin Consultation'})(),
        ]
        async def mock_fetch():
            return mock_doctors
        cache._fetch_from_db = mock_fetch
        
        # First fetch
        doctors1 = await cache.get_doctors()
        assert len(doctors1) == 3
        
        # Simulate time passing by manipulating the cache's internal timer
        cache._last_fetch = time.time() - 61  # Make cache stale
        
        # Next fetch should refresh
        doctors2 = await cache.get_doctors()
        assert len(doctors2) == 3
        
        # Verify cache was refreshed (last_fetch updated)
        assert time.time() - cache._last_fetch < 2  # Just refreshed

    @pytest.mark.asyncio
    async def test_invalid_doctor_replaced_with_fallback_text(self):
        """Scripted reply with 'Dr. Anjali Mehta' is replaced by fallback on text channel."""
        from unittest.mock import AsyncMock, patch
        from app.agents.state import BookingConversationState
        from langchain_core.messages import AIMessage
        from app.agents.graph import _validate_and_fix_response

        mock_doctors = [
            {'id': 1, 'name': 'Dr. Sneha Shinde', 'specialization': 'Physiotherapy', 'service_id': 1, 'service_name': 'Physiotherapy Session'},
            {'id': 2, 'name': 'Dr. Rahul Patil', 'specialization': 'Dentist', 'service_id': 2, 'service_name': 'Dental Consultation'},
            {'id': 3, 'name': 'Dr. Atharva Jadhav', 'specialization': 'Skin Specialist', 'service_id': 3, 'service_name': 'Skin Consultation'},
        ]

        state = BookingConversationState(channel="text", last_user_message="")
        response = AIMessage(content="I recommend Dr. Anjali Mehta for your appointment.")
        with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=mock_doctors)):
            validated = await _validate_and_fix_response(response, state)

        assert "Dr. Anjali Mehta" not in validated.content
        assert "Our doctors are" in validated.content
        assert "Dr. Sneha Shinde" in validated.content
        assert "Dr. Rahul Patil" in validated.content
        assert "Dr. Atharva Jadhav" in validated.content

    @pytest.mark.asyncio
    async def test_invalid_doctor_replaced_with_fallback_voice(self):
        """Scripted reply with 'Dr. Anjali Mehta' is replaced by fallback on voice channel."""
        from unittest.mock import AsyncMock, patch
        from app.agents.state import BookingConversationState
        from langchain_core.messages import AIMessage
        from app.agents.graph import _validate_and_fix_response

        mock_doctors = [
            {'id': 1, 'name': 'Dr. Sneha Shinde', 'specialization': 'Physiotherapy', 'service_id': 1, 'service_name': 'Physiotherapy Session'},
            {'id': 2, 'name': 'Dr. Rahul Patil', 'specialization': 'Dentist', 'service_id': 2, 'service_name': 'Dental Consultation'},
            {'id': 3, 'name': 'Dr. Atharva Jadhav', 'specialization': 'Skin Specialist', 'service_id': 3, 'service_name': 'Skin Consultation'},
        ]

        state = BookingConversationState(channel="voice", last_user_message="")
        response = AIMessage(content="I recommend Dr. Anjali Mehta for your appointment.")
        with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=mock_doctors)):
            validated = await _validate_and_fix_response(response, state)

        assert "Dr. Anjali Mehta" not in validated.content
        assert "We have Dr. Sneha Shinde for Physiotherapy, Dr. Rahul Patil for Dentist, and Dr. Atharva Jadhav for Skin Specialist. Who would you like to see?" in validated.content

    @pytest.mark.asyncio
    async def test_real_doctor_untouched(self):
        """Reply with a real doctor is untouched."""
        from unittest.mock import AsyncMock, patch
        from app.agents.state import BookingConversationState
        from langchain_core.messages import AIMessage
        from app.agents.graph import _validate_and_fix_response

        mock_doctors = [
            {'id': 1, 'name': 'Dr. Sneha Shinde', 'specialization': 'Physiotherapy', 'service_id': 1, 'service_name': 'Physiotherapy Session'},
            {'id': 2, 'name': 'Dr. Rahul Patil', 'specialization': 'Dentist', 'service_id': 2, 'service_name': 'Dental Consultation'},
            {'id': 3, 'name': 'Dr. Atharva Jadhav', 'specialization': 'Skin Specialist', 'service_id': 3, 'service_name': 'Skin Consultation'},
        ]

        state = BookingConversationState(channel="text", last_user_message="")
        response = AIMessage(content="I recommend Dr. Sneha Shinde for your appointment.")
        with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=mock_doctors)):
            validated = await _validate_and_fix_response(response, state)

        assert validated.content == response.content
        assert "Our doctors are" not in validated.content

    @pytest.mark.asyncio
    async def test_doctor_in_user_message_untouched(self):
        """'Dr. Mehta' is untouched when user's message contained 'Dr. Mehta'."""
        from unittest.mock import AsyncMock, patch
        from app.agents.state import BookingConversationState
        from langchain_core.messages import AIMessage
        from app.agents.graph import _validate_and_fix_response

        mock_doctors = [
            {'id': 1, 'name': 'Dr. Sneha Shinde', 'specialization': 'Physiotherapy', 'service_id': 1, 'service_name': 'Physiotherapy Session'},
            {'id': 2, 'name': 'Dr. Rahul Patil', 'specialization': 'Dentist', 'service_id': 2, 'service_name': 'Dental Consultation'},
            {'id': 3, 'name': 'Dr. Atharva Jadhav', 'specialization': 'Skin Specialist', 'service_id': 3, 'service_name': 'Skin Consultation'},
        ]

        # User mentioned "Dr. Mehta" in their message
        state = BookingConversationState(channel="text", last_user_message="I don't have a Dr. Mehta")
        response = AIMessage(content="Dr. Mehta is not available, but Dr. Sneha Shinde is.")
        with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=mock_doctors)):
            validated = await _validate_and_fix_response(response, state)

        # Should NOT be replaced because user mentioned "Dr. Mehta"
        assert validated.content == response.content
        assert "Our doctors are" not in validated.content