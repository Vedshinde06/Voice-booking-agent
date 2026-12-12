"""Worker side of end_call: hang up only after the goodbye has fully played out.

Uses fakes and a text-only AgentSession; no LiveKit server or network.
"""

import asyncio
import json
import sys

sys.path.insert(0, 'F:\\Projects\\Booking_agent')

import httpx
import pytest
import livekit.agents
from livekit.agents import AgentSession, SpeechCreatedEvent

from voice.agent import BookingVoiceAgent, hang_up_after_goodbye, _StubLLM
from voice.backend_client import BackendClient, BackendReply, ERROR_TEXT
from voice.speech_text import speakable_for_tts

GOODBYE = "Thank you for calling, have a great day, goodbye!"


class FakeChatMessage:
    def __init__(self, role: str, text_content: str):
        self.role = role
        self.text_content = text_content


class FakeChatContext:
    def __init__(self, items: list):
        self.items = items


class TurnBackend:
    """Fake backend client with chat_turn (current client)."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    async def chat_turn(self, message: str, session_id: str) -> BackendReply:
        self.calls += 1
        return self.replies.pop(0)


class OldBackend:
    """Fake backend client with only chat() (no end_call support)."""

    async def chat(self, message: str, session_id: str) -> str:
        return GOODBYE


class FakeSpeech:
    def __init__(self, events, playout_seconds=0.2, interrupted=False):
        self.events = events
        self.playout_seconds = playout_seconds
        self.interrupted = interrupted

    async def wait_for_playout(self):
        await asyncio.sleep(self.playout_seconds)
        self.events.append("playout_done")


class FakeSession:
    def __init__(self, events, closed: asyncio.Event):
        self.events = events
        self.closed = closed
        self.drain = None

    def shutdown(self, *, drain=True):
        self.events.append("shutdown")
        self.drain = drain
        self.closed.set()


async def _collect(agent, text):
    ctx = FakeChatContext([FakeChatMessage("user", text)])
    return [chunk async for chunk in agent.llm_node(ctx, [], None)]


# --- llm_node ---------------------------------------------------------------

@pytest.mark.asyncio
async def test_llm_node_end_call_true_requests_hang_up_for_that_speech():
    agent = BookingVoiceAgent(TurnBackend([BackendReply(GOODBYE, end_call=True)]))
    agent._session_id = "room"
    speech = object()
    agent.note_reply_speech(speech)

    chunks = await _collect(agent, "no thank you")

    assert chunks == [speakable_for_tts(GOODBYE)]  # the full goodbye is still spoken
    assert agent.end_call_requested.is_set()
    assert agent.take_end_call_speech() is speech
    assert not agent.end_call_requested.is_set()


@pytest.mark.asyncio
async def test_llm_node_end_call_false_does_not_request_hang_up():
    agent = BookingVoiceAgent(TurnBackend([BackendReply("Which doctor?", end_call=False)]))
    agent._session_id = "room"
    chunks = await _collect(agent, "no")
    assert chunks == [speakable_for_tts("Which doctor?")]
    assert not agent.end_call_requested.is_set()


@pytest.mark.asyncio
async def test_llm_node_client_without_end_call_behaves_as_before():
    agent = BookingVoiceAgent(OldBackend())
    agent._session_id = "room"
    chunks = await _collect(agent, "bye")
    assert chunks == [speakable_for_tts(GOODBYE)]
    assert not agent.end_call_requested.is_set()


# --- hang_up_after_goodbye --------------------------------------------------

@pytest.mark.asyncio
async def test_hang_up_waits_for_goodbye_playout_before_closing():
    events = []
    closed = asyncio.Event()
    session = FakeSession(events, closed)
    speech = FakeSpeech(events, playout_seconds=0.3)

    task = asyncio.create_task(
        hang_up_after_goodbye(session, speech, closed, disconnect=lambda: events.append("disconnect"))
    )
    await asyncio.sleep(0.1)
    assert events == []  # still playing: nothing closed yet

    assert await task is True
    assert events == ["playout_done", "shutdown", "disconnect"]
    assert session.drain is True


@pytest.mark.asyncio
async def test_hang_up_skipped_when_goodbye_interrupted():
    events = []
    closed = asyncio.Event()
    session = FakeSession(events, closed)
    speech = FakeSpeech(events, playout_seconds=0.05, interrupted=True)

    ended = await hang_up_after_goodbye(session, speech, closed, disconnect=lambda: events.append("disconnect"))

    assert ended is False
    assert events == ["playout_done"]


@pytest.mark.asyncio
async def test_hang_up_disconnects_even_if_close_event_is_late():
    events = []
    closed = asyncio.Event()

    class SlowCloseSession(FakeSession):
        def shutdown(self, *, drain=True):
            self.events.append("shutdown")

    ended = await hang_up_after_goodbye(
        SlowCloseSession(events, closed),
        FakeSpeech(events, playout_seconds=0.01),
        closed,
        disconnect=lambda: events.append("disconnect"),
        close_timeout=0.05,
    )
    assert ended is True
    assert events == ["playout_done", "shutdown", "disconnect"]


# --- with a real (text-only) AgentSession -----------------------------------

@pytest.mark.asyncio
async def test_agent_session_goodbye_plays_out_then_session_closes():
    backend = TurnBackend([BackendReply(GOODBYE, end_call=True)])
    agent = BookingVoiceAgent(backend)
    agent._session_id = "test-room"
    session = AgentSession(
        stt=None,
        tts=None,
        llm=_StubLLM(),
        vad=None,
        turn_handling=livekit.agents.TurnHandlingOptions(turn_detection=None),
    )
    closed = asyncio.Event()
    session.on("close", lambda *_: closed.set())

    # Same wiring as the entrypoint
    @session.on("speech_created")
    def _on_speech_created(event: SpeechCreatedEvent) -> None:
        if event.source == "generate_reply":
            agent.note_reply_speech(event.speech_handle)

    await session.start(agent=agent)
    result = await session.run(user_input="no thank you")
    assistant = [e for e in result.events if e.item.role == "assistant"]
    assert assistant[0].item.text_content == speakable_for_tts(GOODBYE)

    assert agent.end_call_requested.is_set()
    speech = agent.take_end_call_speech()
    assert speech is not None
    disconnected = []

    ended = await hang_up_after_goodbye(session, speech, closed, disconnect=lambda: disconnected.append(True))

    assert ended is True
    assert speech.done() and not speech.interrupted  # goodbye fully played, not cut
    assert closed.is_set()
    assert disconnected == [True]


# --- BackendClient.chat_turn -------------------------------------------------

def _client_returning(status, body):
    def handler(request: httpx.Request):
        assert json.loads(request.content)["channel"] == "voice"
        return httpx.Response(status_code=status, json=body)
    return BackendClient.for_test(
        base_url="http://test", timeout=5.0, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


@pytest.mark.asyncio
async def test_chat_turn_reads_end_call_true():
    reply = await _client_returning(200, {"response": GOODBYE, "end_call": True}).chat_turn("bye", "s")
    assert reply == BackendReply(GOODBYE, end_call=True)


@pytest.mark.asyncio
async def test_chat_turn_missing_end_call_is_false():
    client = _client_returning(200, {"response": "Hello"})
    assert await client.chat_turn("hi", "s") == BackendReply("Hello", end_call=False)
    assert await client.chat("hi", "s") == "Hello"


@pytest.mark.asyncio
async def test_chat_turn_error_never_ends_call():
    reply = await _client_returning(500, {"detail": "x", "end_call": True}).chat_turn("bye", "s")
    assert reply == BackendReply(ERROR_TEXT, end_call=False)


# --- delete_room (ends the call for the caller) -----------------------------

def _recording_delete_room(events, fail=None):
    """Fake ctx.delete_room: returns an awaitable, like the real one."""
    def delete_room():
        events.append("delete_room_called")
        if fail == "sync":
            raise RuntimeError("no api credentials")

        async def _run():
            await asyncio.sleep(0.01)
            if fail == "async":
                raise RuntimeError("room service unavailable")
            events.append("room_deleted")
        return asyncio.ensure_future(_run())
    return delete_room


@pytest.mark.asyncio
async def test_delete_room_called_only_after_goodbye_and_session_close():
    events = []
    closed = asyncio.Event()
    task = asyncio.create_task(
        hang_up_after_goodbye(
            FakeSession(events, closed),
            FakeSpeech(events, playout_seconds=0.3),
            closed,
            disconnect=lambda: events.append("disconnect"),
            delete_room=_recording_delete_room(events),
        )
    )
    await asyncio.sleep(0.1)
    assert events == []  # goodbye still playing: room not deleted

    assert await task is True
    assert events == ["playout_done", "shutdown", "delete_room_called", "room_deleted", "disconnect"]


@pytest.mark.asyncio
async def test_delete_room_not_called_when_goodbye_interrupted():
    events = []
    closed = asyncio.Event()
    ended = await hang_up_after_goodbye(
        FakeSession(events, closed),
        FakeSpeech(events, playout_seconds=0.05, interrupted=True),
        closed,
        disconnect=lambda: events.append("disconnect"),
        delete_room=_recording_delete_room(events),
    )
    assert ended is False
    assert events == ["playout_done"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", ["sync", "async"])
async def test_delete_room_failure_does_not_crash_worker(fail, caplog):
    events = []
    closed = asyncio.Event()
    with caplog.at_level("WARNING"):
        ended = await hang_up_after_goodbye(
            FakeSession(events, closed),
            FakeSpeech(events, playout_seconds=0.01),
            closed,
            disconnect=lambda: events.append("disconnect"),
            delete_room=_recording_delete_room(events, fail=fail),
        )
    assert ended is True
    # session closed before the delete attempt, and the worker still disconnects
    assert events == ["playout_done", "shutdown", "delete_room_called", "disconnect"]
    assert closed.is_set()
    assert "delete_room failed" in caplog.text


@pytest.mark.asyncio
async def test_delete_room_hanging_does_not_block_disconnect():
    events = []
    closed = asyncio.Event()

    def hanging_delete_room():
        events.append("delete_room_called")
        return asyncio.ensure_future(asyncio.sleep(10))

    ended = await hang_up_after_goodbye(
        FakeSession(events, closed),
        FakeSpeech(events, playout_seconds=0.01),
        closed,
        disconnect=lambda: events.append("disconnect"),
        delete_room=hanging_delete_room,
        delete_timeout=0.05,
    )
    assert ended is True
    assert events == ["playout_done", "shutdown", "delete_room_called", "disconnect"]
