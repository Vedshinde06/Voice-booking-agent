"""
Tests for channel field in chat requests and system prompt.
"""
import pytest
from app.prompts.booking import build_system_prompt
from app.agents.state import BookingConversationState


def test_build_system_prompt_channel():
    """Test that build_system_prompt includes VOICE CALL RULES for voice channel."""
    state = BookingConversationState()

    # Test text channel - should NOT contain VOICE CALL RULES
    prompt_text = build_system_prompt(state, "text")
    assert "VOICE CALL RULES" not in prompt_text

    # Test voice channel - should contain VOICE CALL RULES
    prompt_voice = build_system_prompt(state, "voice")
    assert "VOICE CALL RULES" in prompt_voice
    assert "Reply in at most 2 short sentences" in prompt_voice
    assert "Never use markdown" in prompt_voice
    assert "Say dates like" in prompt_voice


def test_chat_request_channel_default():
    """Test that ChatRequest defaults channel to 'text'."""
    from app.routers.agent import ChatRequest

    # Without channel
    req = ChatRequest(message="hello", session_id="test-session-123")
    assert req.channel == "text"

    # With explicit text
    req2 = ChatRequest(message="hello", session_id="test-session-123", channel="text")
    assert req2.channel == "text"

    # With voice
    req3 = ChatRequest(message="hello", session_id="test-session-123", channel="voice")
    assert req3.channel == "voice"


def test_booking_conversation_state_channel_default():
    """Test that BookingConversationState defaults channel to 'text'."""
    state = BookingConversationState()
    assert state.channel == "text"

    # Can be overridden
    state2 = BookingConversationState(channel="voice")
    assert state2.channel == "voice"


if __name__ == "__main__":
    test_build_system_prompt_channel()
    test_chat_request_channel_default()
    test_booking_conversation_state_channel_default()
    print("All tests passed!")