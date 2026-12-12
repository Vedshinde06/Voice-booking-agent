"""
End-of-call after a booking (voice channel).

The full graph (chat_node <-> ToolNode) and BookingAgent.chat run for real with
an in-memory checkpointer. Only the LLM, the doctor loader, the booking API and
the enrichment HTTP client are faked; no booking data is written anywhere.
The HTTP tests go through the /agent/chat router with BookingAgent.chat mocked.
"""
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.graph import ANYTHING_ELSE_QUESTION, VOICE_GOODBYE_TEXT, create_booking_graph
from app.agents.state import BookingConversationState
from app.schemas.booking import BookingResponse
from app.utils.consent import is_affirmation, is_closing_reply

BOOKED_REPLY = (
    "You're booked with Dr. Sneha Shinde on Monday, 14 December at 10 AM, "
    "pending the doctor's approval. Is there anything else I can help you with?"
)


class BookingFakeLLM:
    """Deterministic stand-in for the chat model."""

    def __init__(self, booked_reply: str = BOOKED_REPLY):
        self.calls = 0
        self.booked_reply = booked_reply
        self._n = 0

    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        self.calls += 1
        last = messages[-1]
        if isinstance(last, ToolMessage):
            if last.content.startswith("Booking created"):
                return AIMessage(content=self.booked_reply)
            return AIMessage(content="Sorry, that didn't work.")

        text = last.content
        if is_affirmation(text):
            self._n += 1
            return AIMessage(
                content="",
                tool_calls=[{"name": "confirm_booking", "args": {}, "id": f"call_{self._n}"}],
            )
        if "another" in text.lower():
            return AIMessage(content="Sure, which doctor would you like to see?")
        return AIMessage(content="Sorry, I didn't catch that. Could you say it again?")


class _Resp:
    is_success = False
    status_code = 404

    def json(self):
        return {}


class _EnrichClient:
    async def get(self, url):
        return _Resp()


@asynccontextmanager
async def _enrich_client_cm():
    yield _EnrichClient()


async def _fake_create_booking(request):
    now = datetime.now(timezone.utc)
    return BookingResponse(
        id=101,
        user_id=request.user_id,
        provider_id=request.provider_id,
        service_id=request.service_id,
        start_time=request.start_time,
        end_time=request.end_time,
        status="pending",
        created_at=now,
    )


def _make_harness(fake_llm):
    original_graph = graph_module.booking_graph
    create_booking_graph(MemorySaver())
    patches = (
        patch("app.services.llm.client.get_llm_client", return_value=fake_llm),
        patch("app.agents.graph.get_doctors", AsyncMock(return_value=[])),
        patch("app.tools.booking_tools.create_booking_backend", _fake_create_booking),
        patch("app.tools.booking_tools.get_http_client", _enrich_client_cm),
    )
    return original_graph, patches


@pytest.fixture
def harness():
    fake_llm = BookingFakeLLM()
    original_graph, patches = _make_harness(fake_llm)
    with patches[0], patches[1], patches[2], patches[3]:
        yield fake_llm
    graph_module.booking_graph = original_graph


async def _seed_proposed_booking(session_id: str, channel: str = "voice") -> None:
    """Put a session in the state right after propose_booking: user known, slot chosen."""
    await graph_module.booking_graph.aupdate_state(
        {"configurable": {"thread_id": session_id}},
        {
            "messages": [
                HumanMessage(content="The 10 AM slot please."),
                AIMessage(content="Dr. Sneha Shinde on Monday, 14 December at 10 AM. Shall I book it?"),
            ],
            "user_id": 1,
            "user_name": "Test Caller",
            "user_phone": "9876543210",
            "provider_id": 1,
            "service_id": 1,
            "date": date.today() + timedelta(days=2),
            "selected_slot": {"start_time": "10:00:00", "end_time": "10:30:00"},
            "turn_count": 3,
            "proposed_at_turn": 3,
            "channel": channel,
        },
        as_node="chat_node",
    )


async def _state(session_id: str) -> BookingConversationState:
    snap = await graph_module.booking_graph.aget_state({"configurable": {"thread_id": session_id}})
    return BookingConversationState(**snap.values)


# ---------------------------------------------------------------------------
# (a) booking, then "no thank you" -> end_call with a one-sentence goodbye
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_booking_then_no_thank_you_ends_call(harness):
    fake_llm = harness
    agent = BookingAgent()
    session = "voice-end-call-a"
    await _seed_proposed_booking(session)

    booked = await agent.chat("Yes, book it.", session, channel="voice")
    assert booked["booking"] is not None
    assert booked["step"] == "completed"
    assert booked["end_call"] is False
    assert "anything else" in booked["response"].lower()
    assert (await _state(session)).awaiting_anything_else is True

    llm_calls_before = fake_llm.calls
    bye = await agent.chat("No, thank you.", session, channel="voice")

    assert bye["end_call"] is True
    assert bye["response"] == VOICE_GOODBYE_TEXT
    # exactly one sentence
    assert bye["response"].count(".") + bye["response"].count("!") + bye["response"].count("?") == 1
    # the goodbye is fixed text: the LLM is not called for it
    assert fake_llm.calls == llm_calls_before
    state = await _state(session)
    assert state.awaiting_anything_else is False
    assert isinstance(state.messages[-1], AIMessage)
    assert state.messages[-1].content == VOICE_GOODBYE_TEXT


@pytest.mark.asyncio
@pytest.mark.parametrize("closing", ["no", "No thanks", "That's all.", "thank you", "Bye!", "nothing else, thanks"])
async def test_booking_then_other_closings_end_call(harness, closing):
    agent = BookingAgent()
    session = f"voice-close-{abs(hash(closing)) % 10**8:08d}"
    await _seed_proposed_booking(session)
    await agent.chat("Yes.", session, channel="voice")

    r = await agent.chat(closing, session, channel="voice")
    assert r["end_call"] is True
    assert r["response"] == VOICE_GOODBYE_TEXT


@pytest.mark.asyncio
async def test_anything_else_question_added_when_model_leaves_it_out():
    """The end-call rule needs the booking reply to ask the question; it is added if missing."""
    fake_llm = BookingFakeLLM(
        booked_reply="You're booked with Dr. Sneha Shinde on Monday, 14 December at 10 AM, pending approval."
    )
    original_graph, patches = _make_harness(fake_llm)
    try:
        with patches[0], patches[1], patches[2], patches[3]:
            agent = BookingAgent()
            session = "voice-end-call-q"
            await _seed_proposed_booking(session)
            booked = await agent.chat("Yes.", session, channel="voice")
            assert booked["response"].endswith(ANYTHING_ELSE_QUESTION)
            r = await agent.chat("No thanks.", session, channel="voice")
            assert r["end_call"] is True
    finally:
        graph_module.booking_graph = original_graph


# ---------------------------------------------------------------------------
# (b) "no" before any booking never ends the call
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_no_before_booking_never_ends_call(harness):
    fake_llm = harness
    agent = BookingAgent()
    session = "voice-end-call-b"

    for msg in ["no", "No thank you.", "bye", "that's all"]:
        r = await agent.chat(msg, session, channel="voice")
        assert r["end_call"] is False, msg
        assert r["response"] != VOICE_GOODBYE_TEXT

    # Also after a slot is proposed but not yet booked
    session2 = "voice-end-call-b2"
    await _seed_proposed_booking(session2)
    r = await agent.chat("No, thank you.", session2, channel="voice")
    assert r["end_call"] is False
    assert r["booking"] is None
    assert (await _state(session2)).awaiting_anything_else is False


# ---------------------------------------------------------------------------
# (c) booking, then "actually book another" continues normally
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_booking_then_book_another_continues(harness):
    fake_llm = harness
    agent = BookingAgent()
    session = "voice-end-call-c"
    await _seed_proposed_booking(session)
    await agent.chat("Yes.", session, channel="voice")
    assert (await _state(session)).awaiting_anything_else is True

    llm_calls_before = fake_llm.calls
    r = await agent.chat("Actually, book another appointment.", session, channel="voice")

    assert r["end_call"] is False
    assert r["response"] == "Sure, which doctor would you like to see?"
    assert fake_llm.calls == llm_calls_before + 1
    # The state is cleared: a later "no" no longer ends the call
    assert (await _state(session)).awaiting_anything_else is False
    r = await agent.chat("no", session, channel="voice")
    assert r["end_call"] is False


# ---------------------------------------------------------------------------
# (d) chat channel: no end_call anywhere
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_chat_channel_has_no_end_call(harness):
    agent = BookingAgent()
    session = "text-end-call-d"
    await _seed_proposed_booking(session, channel="text")

    booked = await agent.chat("Yes.", session, channel="text")
    assert booked["booking"] is not None
    assert "end_call" not in booked
    assert booked["response"] == BOOKED_REPLY  # text reply is not rewritten
    assert (await _state(session)).awaiting_anything_else is False

    r = await agent.chat("No, thank you.", session, channel="text")
    assert "end_call" not in r
    assert r["response"] != VOICE_GOODBYE_TEXT


_AGENT_RESULT = {
    "response": "OK",
    "step": "collect_user",
    "slots": [],
    "booking": None,
    "selected_slot": None,
    "availability": None,
    "provider_id": None,
    "service_id": None,
}


@asynccontextmanager
async def _router_client(agent_result: dict):
    """/agent/chat on a minimal app: development settings, BookingAgent.chat mocked, no DB."""
    import sys
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.core.database import get_db

    agent_router = sys.modules["app.routers.agent"]  # the module currently loaded
    app = FastAPI()
    app.include_router(agent_router.router)

    async def _no_db():
        yield None

    app.dependency_overrides[get_db] = _no_db
    with (
        patch.object(agent_router, "get_settings", return_value=SimpleNamespace(environment="development")),
        patch.object(agent_router.booking_agent, "chat", new_callable=AsyncMock, return_value=agent_result),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client


@pytest.mark.asyncio
async def test_http_chat_channel_response_has_no_end_call():
    async with _router_client(dict(_AGENT_RESULT)) as client:
        resp = await client.post(
            "/agent/chat",
            json={"message": "hello", "session_id": "text-http-12345678", "channel": "text"},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "end_call" not in body
    assert set(body) == set(_AGENT_RESULT)


@pytest.mark.asyncio
@pytest.mark.parametrize("end_call", [True, False])
async def test_http_voice_response_has_end_call(end_call):
    result = {**_AGENT_RESULT, "response": VOICE_GOODBYE_TEXT, "end_call": end_call}
    async with _router_client(result) as client:
        resp = await client.post(
            "/agent/chat",
            json={"message": "no thanks", "session_id": "voice-http-12345678", "channel": "voice"},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["end_call"] is end_call
    assert body["response"] == VOICE_GOODBYE_TEXT
    assert set(body) == set(_AGENT_RESULT) | {"end_call"}


# ---------------------------------------------------------------------------
# is_closing_reply
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "no", "No.", "nope", "no thanks", "No thank you", "no, that's all", "that's all",
    "That's it, thanks", "thank you", "Thank you so much!", "thanks", "bye", "Goodbye",
    "ok bye", "I'm good, thanks", "nothing else", "No, nothing else, thank you", "all good",
])
def test_is_closing_reply_true(text):
    assert is_closing_reply(text) is True


@pytest.mark.parametrize("text", [
    "", "   ", "yes", "okay", "Actually book another", "no, book another one",
    "no wait", "Can I change the time?", "no, I want a different doctor",
    "Yes, one more thing", "thanks, also what are your hours",
])
def test_is_closing_reply_false(text):
    assert is_closing_reply(text) is False
