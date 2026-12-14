"""The "One moment." filler must reach TTS before a slow backend answers.

llm_node output is fed to TTS through the same blingfire sentence stream that
livekit-agents' inference TTS uses (tts._provider_format.sentence_tokenizer).
That stream holds back a lone sentence until more text, flush() or end_input()
arrives. AgentActivity ends a TTS segment (end_input) on each FlushSentinel
yielded from llm_node; the driver below mirrors that.
"""

import asyncio
import dataclasses
import sys
import time

import pytest

sys.path.insert(0, 'F:\\Projects\\Booking_agent')

from livekit.agents import FlushSentinel
from livekit.agents.tts._provider_format import sentence_tokenizer

import voice.agent as agent_module
from voice.agent import BookingVoiceAgent, FILLER_TEXT
from voice.config import load_config
from voice.speech_text import speakable_for_tts

FILLER_DELAY = 2.0


class TimedFakeBackend:
    """Fake backend that answers after `delay` seconds and records when it did."""

    def __init__(self, delay: float, response: str = "Your appointment is booked."):
        self.delay = delay
        self.response = response
        self.returned_at: float | None = None

    async def chat(self, message: str, session_id: str) -> str:
        await asyncio.sleep(self.delay)
        self.returned_at = time.monotonic()
        return self.response


class _Msg:
    def __init__(self, role, text_content):
        self.role = role
        self.text_content = text_content


class _Ctx:
    def __init__(self, items):
        self.items = items


@pytest.fixture
def filler_after_2s(monkeypatch):
    """Pin the filler delay to 2.0 s regardless of any local env override."""
    monkeypatch.setattr(
        agent_module,
        "settings",
        dataclasses.replace(agent_module.settings, filler_after_seconds=FILLER_DELAY),
    )


async def _drive_to_tts(agent, honor_flush: bool = True):
    """Run llm_node and feed its output to the TTS sentence tokenizer.

    Returns (chunks yielded by llm_node, [(monotonic_time, token sent to TTS)]).
    One tokenizer stream per segment; a FlushSentinel ends the segment.
    """
    chunks: list = []
    sent: list[tuple[float, str]] = []
    consumers: list[asyncio.Task] = []

    async def _consume(stream):
        async for ev in stream:
            sent.append((time.monotonic(), ev.token))

    def _new_stream():
        stream = sentence_tokenizer("inworld", expressive=False).stream()
        consumers.append(asyncio.create_task(_consume(stream)))
        return stream

    stream = None
    async for chunk in agent.llm_node(_Ctx([_Msg("user", "book me in")]), [], None):
        chunks.append(chunk)
        if isinstance(chunk, FlushSentinel):
            if honor_flush and stream is not None:
                stream.end_input()
                stream = None
            await asyncio.sleep(0)  # let the consumer pick up emitted tokens
            continue
        if stream is None:
            stream = _new_stream()
        stream.push_text(chunk)
        await asyncio.sleep(0)
    if stream is not None:
        stream.end_input()
    await asyncio.gather(*consumers)
    return chunks, sent


def test_filler_default_delay_is_2s(monkeypatch):
    monkeypatch.delenv("FILLER_AFTER_SECONDS", raising=False)
    assert load_config().filler_after_seconds == 2.0


@pytest.mark.asyncio
async def test_slow_backend_filler_reaches_tts_before_backend_result(filler_after_2s):
    backend = TimedFakeBackend(delay=3.0)
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    started = time.monotonic()
    chunks, sent = await _drive_to_tts(agent)

    assert chunks[0] == FILLER_TEXT
    assert isinstance(chunks[1], FlushSentinel)

    filler_at, filler_token = sent[0]
    assert filler_token.strip() == FILLER_TEXT.strip()
    # Sent to TTS at ~2 s, a full second before the backend returned at ~3 s
    assert FILLER_DELAY - 0.1 <= filler_at - started < 3.0
    assert filler_at < backend.returned_at
    # The reply is spoken separately afterwards, not merged with the filler
    assert all(FILLER_TEXT.strip() not in tok for _, tok in sent[1:])
    assert "".join(tok for _, tok in sent[1:]).strip() == speakable_for_tts(backend.response).strip()
    assert all(t >= backend.returned_at for t, _ in sent[1:])


@pytest.mark.asyncio
async def test_fast_backend_no_filler(filler_after_2s):
    backend = TimedFakeBackend(delay=1.5)
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    chunks, sent = await _drive_to_tts(agent)

    assert chunks == [speakable_for_tts(backend.response)]
    assert not any(isinstance(c, FlushSentinel) for c in chunks)
    assert all(FILLER_TEXT.strip() not in tok for _, tok in sent)


@pytest.mark.asyncio
async def test_without_flush_filler_is_held_until_reply(filler_after_2s):
    """Root cause: with no segment end, the tokenizer holds the lone filler sentence."""
    backend = TimedFakeBackend(delay=3.0)
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-session"

    _, sent = await _drive_to_tts(agent, honor_flush=False)

    assert sent, "tokens should be emitted at end of stream"
    assert all(t >= backend.returned_at for t, _ in sent)
