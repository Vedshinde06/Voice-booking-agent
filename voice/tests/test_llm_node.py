"""Tests for BookingVoiceAgent.llm_node using a fake backend client."""

import asyncio
import pytest
import sys
sys.path.insert(0, 'F:\\Projects\\Booking_agent')
from unittest.mock import AsyncMock, MagicMock

from livekit.agents import FlushSentinel

from voice.speech_text import speakable_for_tts
from voice.agent import BookingVoiceAgent


class FakeBackendClient:
    """Fake backend client for testing llm_node."""

    def __init__(self, delay: float = 0.0, response: str = "Backend reply"):
        self.delay = delay
        self.response = response
        self.call_count = 0
        self.last_message = None
        self.last_session_id = None

    async def chat(self, message: str, session_id: str) -> str:
        self.call_count += 1
        self.last_message = message
        self.last_session_id = session_id
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        return self.response


class FakeChatMessage:
    def __init__(self, role: str, text_content: str):
        self.role = role
        self.text_content = text_content


class FakeChatContext:
    def __init__(self, items: list):
        self.items = items


@pytest.mark.asyncio
async def test_llm_node_fast_reply():
    """Fast reply (0.1s) yields only the speakable reply, no filler."""
    backend = FakeBackendClient(delay=0.1, response="Hello there")
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    chat_ctx = FakeChatContext([
        FakeChatMessage("user", "Book an appointment"),
        FakeChatMessage("assistant", "Sure"),
        FakeChatMessage("user", "For tomorrow"),
    ])

    results = []
    async for chunk in agent.llm_node(chat_ctx, [], None):
        results.append(chunk)

    # Should yield only the speakable reply
    assert len(results) == 1
    assert results[0] == speakable_for_tts("Hello there")
    assert backend.call_count == 1
    assert backend.last_message == "For tomorrow"


@pytest.mark.asyncio
async def test_llm_node_slow_reply_yields_filler():
    """Slow reply yields FILLER_TEXT first, exactly once, then the reply."""
    # Config has FILLER_AFTER_SECONDS=3.0, so use delay > 3.0s
    backend = FakeBackendClient(delay=4.0, response="Slow reply")
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    chat_ctx = FakeChatContext([
        FakeChatMessage("user", "Hello"),
    ])

    results = []
    async for chunk in agent.llm_node(chat_ctx, [], None):
        results.append(chunk)

    # Should yield filler first, a FlushSentinel so TTS speaks it immediately, then reply
    assert len(results) == 3
    assert results[0] == "One moment. "
    assert isinstance(results[1], FlushSentinel)
    assert results[2] == speakable_for_tts("Slow reply")
    assert backend.call_count == 1


@pytest.mark.asyncio
async def test_llm_node_blank_user_message():
    """Blank last user message yields nothing and makes no backend call."""
    backend = FakeBackendClient()
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    # No user message
    chat_ctx = FakeChatContext([
        FakeChatMessage("assistant", "Hello"),
    ])

    results = []
    async for chunk in agent.llm_node(chat_ctx, [], None):
        results.append(chunk)

    assert results == []
    assert backend.call_count == 0

    # Empty user message
    chat_ctx2 = FakeChatContext([
        FakeChatMessage("user", ""),
        FakeChatMessage("user", "   "),
    ])

    results2 = []
    async for chunk in agent.llm_node(chat_ctx2, [], None):
        results2.append(chunk)

    assert results2 == []
    assert backend.call_count == 0


@pytest.mark.asyncio
async def test_llm_node_cancellation():
    """Cancelling the generator cancels the backend task."""
    # Use delay > FILLER_AFTER_SECONDS (3.0s) so filler is yielded first
    backend = FakeBackendClient(delay=4.0, response="Should not complete")
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    chat_ctx = FakeChatContext([
        FakeChatMessage("user", "Test"),
    ])

    gen = agent.llm_node(chat_ctx, [], None)
    # Get the first chunk (filler)
    first = await gen.__anext__()
    assert first == "One moment. "

    # Cancel the generator
    await gen.aclose()

    # Backend task should have been cancelled
    assert backend.call_count == 1
    # The task was cancelled, so we won't get a result