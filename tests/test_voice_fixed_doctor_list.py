"""
Voice "yes" turn after the readback: code speaks "you're all set" + doctor list.

When register_user registers the caller right after they confirmed the
readback, the graph ends the turn with a code-built sentence (doctor list from
ordered_providers()) and does not call the model again. The full graph and
BookingAgent.chat run for real; only the model, the doctor loader and the
users HTTP API are faked (no DB, no network).
"""
import logging
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.graph import _registered_doctor_list_text, create_booking_graph
from app.agents.state import BookingConversationState
from app.services.doctor_cache import DoctorInfo
from tests.test_voice_identity_flow import FakeUsersAPI, PromptFollowingFakeLLM

INTRO = "Hi, I'm Vedant Shinde, my number is 98765 43210."
MODEL_REPLY = "Thanks. Which doctor would you like to see?"

# Deliberately out of id order: the reply must follow ordered_providers().
DOCTORS = [
    DoctorInfo(id=3, name="Dr. Maya Singh", specialization="Skin Specialist",
               service_id=3, service_name="Skin Consultation"),
    DoctorInfo(id=1, name="Dr. Priya Shah", specialization="Physiotherapy",
               service_id=1, service_name="Physiotherapy Session"),
    DoctorInfo(id=2, name="Dr. Ravi Kumar", specialization="Dentist",
               service_id=2, service_name="Dental Consultation"),
]
EXPECTED = (
    "Great, you're all set, Vedant! Which doctor would you like to see: "
    "Dr. Priya Shah for Physiotherapy, Dr. Ravi Kumar for Dentist "
    "or Dr. Maya Singh for Skin Specialist?"
)


class CountingFakeLLM(PromptFollowingFakeLLM):
    """Counts model calls; fails if asked to speak the post-registration doctor list."""

    def __init__(self, strict: bool = True):
        super().__init__()
        self.strict = strict  # off only where the model must fall back to speaking
        self.calls = 0
        self.systems: list[str] = []

    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        self.calls += 1
        self.systems.append(messages[0].content)
        last = messages[-1]
        if self.strict and isinstance(last, ToolMessage) and isinstance(last.artifact, dict):
            if last.artifact.get("fixed_reply_reason") == "registered_doctor_list":
                raise AssertionError("model asked to speak the doctor list after registration")
        return await super().ainvoke_with_tools(messages, operation)


class FailingCreateUsersAPI(FakeUsersAPI):
    """Phone lookup 404s and user creation fails."""

    def client(self):
        class _Resp:
            def __init__(self, status, body):
                self.status_code = status
                self.is_success = 200 <= status < 300
                self._body = body

            def json(self):
                return self._body

        class _Client:
            async def get(self, url):
                return _Resp(404, {"detail": "not found"})

            async def post(self, url, json):
                return _Resp(500, {"detail": "db down"})

        @asynccontextmanager
        async def _cm():
            yield _Client()

        return _cm()


def _make_harness(doctors, api, strict=True):
    fake_llm = CountingFakeLLM(strict=strict)
    original_graph = graph_module.booking_graph
    create_booking_graph(MemorySaver())
    patches = (
        patch("app.services.llm.client.get_llm_client", return_value=fake_llm),
        patch("app.agents.graph.get_doctors", doctors),
        patch("app.tools.booking_tools.get_http_client", api.client),
    )
    return fake_llm, original_graph, patches


@pytest.fixture
def harness():
    api = FakeUsersAPI()
    fake_llm, original_graph, patches = _make_harness(AsyncMock(return_value=DOCTORS), api)
    with patches[0], patches[1], patches[2]:
        yield fake_llm, api
    graph_module.booking_graph = original_graph


async def _saved_state(session_id: str) -> BookingConversationState:
    snap = await graph_module.booking_graph.aget_state(
        {"configurable": {"thread_id": session_id}}
    )
    return BookingConversationState(**snap.values)


async def _turn(agent, fake_llm, message, session, channel="voice"):
    before = fake_llm.calls
    reply = await agent.chat(message, session, channel=channel)
    return reply, fake_llm.calls - before


async def _readback_then_yes(agent, fake_llm, session):
    await agent.chat(INTRO, session, channel="voice")
    return await _turn(agent, fake_llm, "Yes.", session)


@pytest.mark.asyncio
async def test_yes_turn_one_model_call_and_exact_sentence(harness):
    fake_llm, api = harness
    agent = BookingAgent()

    r, calls = await _readback_then_yes(agent, fake_llm, "fixed-list-1")

    assert calls == 1  # only the call that triggered register_user
    assert r["response"] == EXPECTED
    assert r["end_call"] is False
    assert api.created == [{"id": 1, "name": "Vedant Shinde", "phone": "9876543210"}]


@pytest.mark.asyncio
async def test_fake_model_fails_if_asked_to_speak_doctor_list(harness):
    """Guard for the guard: the fake raises on a registered_doctor_list tool result."""
    fake_llm, _ = harness
    tool_msg = ToolMessage(
        content="Thanks, X! You're now registered.",
        tool_call_id="c1",
        artifact={"fixed_reply_reason": "registered_doctor_list"},
    )
    system = type("S", (), {"content": "VOICE CALL RULES"})()
    with pytest.raises(AssertionError, match="doctor list"):
        await fake_llm.ainvoke_with_tools([system, tool_msg])


@pytest.mark.asyncio
async def test_doctor_list_ai_message_in_saved_history(harness):
    fake_llm, _ = harness
    agent = BookingAgent()
    session = "fixed-list-2"

    await _readback_then_yes(agent, fake_llm, session)

    state = await _saved_state(session)
    tail = state.messages[-4:]
    assert isinstance(tail[0], HumanMessage) and tail[0].content == "Yes."
    assert isinstance(tail[1], AIMessage) and tail[1].tool_calls[0]["name"] == "register_user"
    assert isinstance(tail[2], ToolMessage) and "registered" in tail[2].content
    assert isinstance(tail[3], AIMessage) and tail[3].content == EXPECTED
    assert not tail[3].tool_calls
    assert state.user_id == 1 and state.provider_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "choice, provider_id",
    [("The second one.", 2), ("The skin doctor please.", 3)],
)
async def test_next_turn_still_resolves_doctor_choice(harness, choice, provider_id):
    fake_llm, _ = harness
    agent = BookingAgent()
    session = f"fixed-list-3-{provider_id}"

    await _readback_then_yes(agent, fake_llm, session)
    await agent.chat(choice, session, channel="voice")

    state = await _saved_state(session)
    assert state.resolved_provider_id == provider_id
    assert f"The user chose provider_id={provider_id} " in fake_llm.systems[-1]


@pytest.mark.asyncio
async def test_returning_user_in_db_gets_fixed_list_with_stored_name(harness):
    fake_llm, api = harness
    api.users["9876543210"] = {"id": 5, "name": "Vedant Shinde", "phone": "9876543210"}
    agent = BookingAgent()

    r, calls = await _readback_then_yes(agent, fake_llm, "fixed-list-4")

    assert calls == 1
    assert r["response"] == EXPECTED
    assert api.created == []


@pytest.mark.asyncio
async def test_already_registered_in_call_still_goes_to_model(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "fixed-list-5"

    await _readback_then_yes(agent, fake_llm, session)
    r, calls = await _turn(agent, fake_llm, INTRO, session)

    assert calls == 2  # unchanged: register_user, then the model's reply
    assert r["response"] == MODEL_REPLY
    assert len(api.created) == 1


@pytest.mark.asyncio
async def test_registration_failure_goes_to_model():
    api = FailingCreateUsersAPI()
    fake_llm, original_graph, patches = _make_harness(AsyncMock(return_value=DOCTORS), api)
    try:
        with patches[0], patches[1], patches[2]:
            agent = BookingAgent()
            r, calls = await _readback_then_yes(agent, fake_llm, "fixed-list-6")
            state = await _saved_state("fixed-list-6")
    finally:
        graph_module.booking_graph = original_graph

    assert calls == 2  # register_user error, then the model explains it
    assert r["response"] == "Sorry, could you repeat that?"
    assert state.user_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "loader",
    [AsyncMock(return_value=[]), AsyncMock(side_effect=RuntimeError("db down"))],
    ids=["no-providers", "loader-error"],
)
async def test_no_providers_falls_back_to_model(loader):
    api = FakeUsersAPI()
    fake_llm, original_graph, patches = _make_harness(loader, api, strict=False)
    try:
        with patches[0], patches[1], patches[2]:
            agent = BookingAgent()
            r, calls = await _readback_then_yes(agent, fake_llm, "fixed-list-7")
    finally:
        graph_module.booking_graph = original_graph

    assert calls == 2  # register_user, then the model's reply, as today
    assert r["response"] == MODEL_REPLY


@pytest.mark.asyncio
async def test_chat_channel_unchanged(harness):
    fake_llm, api = harness
    agent = BookingAgent()

    r, calls = await _turn(agent, fake_llm, INTRO, "fixed-list-8", channel="text")

    assert calls == 2
    assert r["response"] == MODEL_REPLY
    assert api.created == [{"id": 1, "name": "Vedant Shinde", "phone": "9876543210"}]


@pytest.mark.asyncio
async def test_log_line_has_no_personal_data(harness, caplog):
    fake_llm, _ = harness
    agent = BookingAgent()
    caplog.set_level(logging.INFO, logger="app.agents.graph")

    await _readback_then_yes(agent, fake_llm, "fixed-list-9")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert "fixed reply, model call skipped, reason=registered_doctor_list" in lines
    for line in lines:
        assert "Vedant" not in line and "Shinde" not in line
        assert not any(ch.isdigit() for ch in line)


def test_sentence_shapes():
    one = DOCTORS[:1]
    two = DOCTORS[1:]
    assert _registered_doctor_list_text(None, one) == (
        "Great, you're all set! Which doctor would you like to see: "
        "Dr. Maya Singh for Skin Specialist?"
    )
    assert _registered_doctor_list_text("  Asha  Rao ", two) == (
        "Great, you're all set, Asha! Which doctor would you like to see: "
        "Dr. Priya Shah for Physiotherapy or Dr. Ravi Kumar for Dentist?"
    )
    # A stored name without the honorific gets "Dr." added, never doubled.
    bare = [DoctorInfo(id=1, name="Neha Joshi", specialization="ENT",
                       service_id=1, service_name="ENT Consultation")]
    assert "Dr. Neha Joshi for ENT" in _registered_doctor_list_text("A", bare)
    assert _registered_doctor_list_text("A", []) is None
