"""Integration tests for BookingVoiceAgent with real AgentSession."""

import asyncio
import pytest
import sys
sys.path.insert(0, 'F:\\Projects\\Booking_agent')

import livekit.agents
from livekit.agents import AgentSession
from livekit.agents.llm import LLM, ChatContext
from typing import AsyncIterable

from voice.agent import BookingVoiceAgent, GREETING_TEXT
from voice.speech_text import speakable_for_tts
from voice.config import settings


# Create a stub LLM that raises if called
class StubLLM(LLM):
    async def chat(self, *, chat_ctx: ChatContext, tools, conn_options, parallel_tool_calls: bool = True, tool_choice, extra_kwargs) -> AsyncIterable:
        raise AssertionError('StubLLM.chat should never be called because llm_node is overridden')
    
    async def __aenter__(self):
        return self
    
    async def __aexit__(self, *args):
        pass


class FakeBackendClient:
    """Fake backend client that returns predefined responses."""
    
    def __init__(self, responses):
        self.responses = responses
        self.call_count = 0
        self.last_message = None
        self.last_session_id = None
    
    async def chat(self, message: str, session_id: str) -> str:
        self.call_count += 1
        self.last_message = message
        self.last_session_id = session_id
        return self.responses[self.call_count - 1] if self.call_count <= len(self.responses) else 'Default'


class SlowFakeBackendClient:
    """Fake backend client that sleeps longer than FILLER_AFTER_SECONDS."""
    
    async def chat(self, message: str, session_id: str) -> str:
        await asyncio.sleep(settings.filler_after_seconds + 0.5)
        return 'Slow reply'


def create_session_and_agent(backend_client):
    """Create a text-only AgentSession with the agent and stub LLM."""
    agent = BookingVoiceAgent(backend_client)
    agent._session_id = 'test-room'
    
    session = AgentSession(
        stt=None,
        tts=None,
        llm=StubLLM(),
        vad=None,
        turn_handling=livekit.agents.TurnHandlingOptions(turn_detection=None),
    )
    
    return session, agent


@pytest.mark.asyncio
async def test_agent_session_first_turn():
    """First user input triggers backend call and produces speakable reply."""
    backend = FakeBackendClient(['Hi Raju. Which doctor would you like?'])
    session, agent = create_session_and_agent(backend)
    
    await session.start(agent=agent)
    result = await session.run(user_input='hello')
    
    # Verify backend was called once with correct message
    assert backend.call_count == 1
    assert backend.last_message == 'hello'
    assert backend.last_session_id == 'test-room'
    
    # Verify assistant reply is the speakable form of backend response
    assert len(result.events) >= 1
    assistant_events = [e for e in result.events if e.item.role == 'assistant']
    assert len(assistant_events) >= 1
    assert assistant_events[0].item.text_content == speakable_for_tts('Hi Raju. Which doctor would you like?')


@pytest.mark.asyncio
async def test_agent_session_second_turn_same_session_id():
    """Second user input uses the same session_id."""
    backend = FakeBackendClient([
        'Hi Raju. Which doctor would you like?',
        'Dr. Atharva Jadhav, skin specialist. What date?',
    ])
    session, agent = create_session_and_agent(backend)
    
    await session.start(agent=agent)
    
    # First turn
    result1 = await session.run(user_input='hello')
    assert backend.call_count == 1
    assert backend.last_session_id == 'test-room'
    
    # Second turn
    result2 = await session.run(user_input='skin doctor')
    assert backend.call_count == 2
    assert backend.last_message == 'skin doctor'
    assert backend.last_session_id == 'test-room'  # Same session_id
    
    # Verify second reply
    assistant_events = [e for e in result2.events if e.item.role == 'assistant']
    assert len(assistant_events) >= 1
    assert assistant_events[0].item.text_content == speakable_for_tts('Dr. Atharva Jadhav, skin specialist. What date?')


@pytest.mark.asyncio
async def test_agent_session_slow_backend_yields_filler():
    """Slow backend yields filler text first, then the reply."""
    backend = SlowFakeBackendClient()
    session, agent = create_session_and_agent(backend)
    
    await session.start(agent=agent)
    result = await session.run(user_input='hello')
    
    # Verify filler text is in the output (chunks are concatenated)
    assistant_events = [e for e in result.events if e.item.role == 'assistant']
    assert len(assistant_events) >= 1
    output = assistant_events[0].item.text_content
    assert 'One moment.' in output
    assert 'Slow reply' in output


@pytest.mark.asyncio
async def test_agent_session_greeting_no_backend_call():
    """Greeting via session.say makes no backend call."""
    backend = FakeBackendClient([])
    session, agent = create_session_and_agent(backend)
    
    await session.start(agent=agent)
    
    # Call greeting
    await session.say(GREETING_TEXT, allow_interruptions=True)
    
    # Backend should not have been called
    assert backend.call_count == 0


if __name__ == '__main__':
    pytest.main([__file__, '-v'])