"""
Voice readback turn: code speaks the fixed readback, no second model call.

When register_user returns the readback on the voice channel, the graph ends
the turn with the exact readback sentence as an AIMessage and does not call
the model again. The full graph and BookingAgent.chat run for real; only the
model, the doctor loader and the users HTTP API are faked (no DB, no network).
"""
import logging

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from unittest.mock import AsyncMock, patch

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.graph import _fixed_reply_request, create_booking_graph
from app.agents.state import BookingConversationState
from tests.test_voice_identity_flow import FakeUsersAPI, PromptFollowingFakeLLM

INTRO = "Hi, I'm Vedant Shinde, my number is 98765 43210."
READBACK = (
    "Let me confirm: your name is Vedant Shinde and your phone number is "
    "987 654 3210. Is that correct?"
)
NEXT_QUESTION = "Thanks. Which doctor would you like to see?"


class CountingFakeLLM(PromptFollowingFakeLLM):
    """Counts model calls and fails if the model is asked to speak a readback."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        self.calls += 1
        last = messages[-1]
        if isinstance(last, ToolMessage) and last.content.startswith("READBACK_REQUIRED"):
            # The voice graph must speak the readback itself.
            if any("VOICE CALL RULES" in m.content for m in messages[:1]):
                raise AssertionError("model called a second time on the voice readback turn")
        return await super().ainvoke_with_tools(messages, operation)


@pytest.fixture
def harness():
    fake_llm = CountingFakeLLM()
    api = FakeUsersAPI()
    original_graph = graph_module.booking_graph
    create_booking_graph(MemorySaver())
    with (
        patch("app.services.llm.client.get_llm_client", return_value=fake_llm),
        patch("app.agents.graph.get_doctors", AsyncMock(return_value=[])),
        patch("app.tools.booking_tools.get_http_client", api.client),
    ):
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


@pytest.mark.asyncio
async def test_readback_turn_calls_model_once_and_speaks_exact_sentence(harness):
    fake_llm, api = harness
    agent = BookingAgent()

    r, calls = await _turn(agent, fake_llm, INTRO, "fixed-readback-1")

    assert calls == 1  # only the call that decided to use register_user
    assert r["response"] == READBACK
    assert r["end_call"] is False
    assert api.created == []  # nothing registered before the caller says yes


@pytest.mark.asyncio
async def test_second_model_call_on_readback_turn_fails_the_test(harness):
    """Guard for the guard: the fake raises if asked to speak the readback."""
    fake_llm, _ = harness
    tool_msg = ToolMessage(content="READBACK_REQUIRED: Say exactly: ...", tool_call_id="c1")
    system = type("S", (), {"content": "VOICE CALL RULES"})()
    with pytest.raises(AssertionError, match="second time"):
        await fake_llm.ainvoke_with_tools([system, tool_msg])


@pytest.mark.asyncio
async def test_readback_ai_message_is_in_saved_history(harness):
    fake_llm, _ = harness
    agent = BookingAgent()
    session = "fixed-readback-2"

    await agent.chat(INTRO, session, channel="voice")

    state = await _saved_state(session)
    tail = state.messages[-4:]
    assert isinstance(tail[0], HumanMessage) and tail[0].content == INTRO
    assert isinstance(tail[1], AIMessage) and tail[1].tool_calls[0]["name"] == "register_user"
    assert isinstance(tail[2], ToolMessage) and tail[2].content.startswith("READBACK_REQUIRED")
    assert isinstance(tail[3], AIMessage) and tail[3].content == READBACK
    assert not tail[3].tool_calls
    assert state.pending_identity == {"name": "vedant shinde", "phone": "9876543210", "turn": 1}
    assert state.user_id is None


@pytest.mark.asyncio
async def test_yes_after_fixed_readback_registers_and_moves_on(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "fixed-readback-3"

    await agent.chat(INTRO, session, channel="voice")
    r, calls = await _turn(agent, fake_llm, "Yes.", session)

    state = await _saved_state(session)
    assert calls == 2  # register_user, then the reply (unchanged)
    assert r["response"] == NEXT_QUESTION
    assert state.user_id == 1
    assert state.pending_identity is None
    assert api.created == [{"id": 1, "name": "Vedant Shinde", "phone": "9876543210"}]
    assert fake_llm.register_calls == [
        {"name": "Vedant Shinde", "phone": "9876543210"},
        {"name": "Vedant Shinde", "phone": "9876543210"},
    ]


@pytest.mark.asyncio
async def test_already_registered_phone_no_readback_model_replies(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "fixed-readback-4"

    await agent.chat(INTRO, session, channel="voice")
    await agent.chat("Yes.", session, channel="voice")
    r, calls = await _turn(agent, fake_llm, INTRO, session)

    assert calls == 2  # unchanged: register_user, then the model's reply
    assert r["response"] == NEXT_QUESTION
    assert len(api.created) == 1


@pytest.mark.asyncio
async def test_blocked_digits_unchanged(harness):
    """Too few digits: register_user is blocked in code and the caller is asked again."""
    fake_llm, api = harness
    agent = BookingAgent()
    session = "fixed-readback-5"

    r, calls = await _turn(agent, fake_llm, "Hi, I'm Vedant Shinde, my number is 98765.", session)

    state = await _saved_state(session)
    assert calls == 1
    assert r["response"] == (
        "Sorry, I heard 5 digits. Could you please say your full 10-digit phone number again?"
    )
    assert not any(isinstance(m, ToolMessage) for m in state.messages)
    assert state.pending_identity is None
    assert api.created == []


@pytest.mark.asyncio
async def test_chat_channel_unchanged(harness):
    fake_llm, api = harness
    agent = BookingAgent()

    r, calls = await _turn(agent, fake_llm, INTRO, "fixed-readback-6", channel="text")

    assert calls == 2  # register_user, then the model's reply
    assert r["response"] == NEXT_QUESTION
    assert "end_call" not in r
    assert api.created == [{"id": 1, "name": "Vedant Shinde", "phone": "9876543210"}]


@pytest.mark.asyncio
async def test_fixed_reply_log_line_has_no_personal_data(harness, caplog):
    fake_llm, _ = harness
    agent = BookingAgent()
    caplog.set_level(logging.INFO, logger="app.agents.graph")

    await agent.chat(INTRO, "fixed-readback-7", channel="voice")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert lines == ["fixed reply, model call skipped, reason=readback"]
    for line in lines:
        assert "Vedant" not in line and "Shinde" not in line
        assert not any(ch.isdigit() for ch in line)


def _state_with(tool_calls, artifact):
    return BookingConversationState(
        channel="voice",
        messages=[
            HumanMessage(content="hi", id="h"),
            AIMessage(content="", tool_calls=tool_calls, id="a"),
            ToolMessage(content="READBACK_REQUIRED: ...", tool_call_id="c1", artifact=artifact, id="t"),
        ],
    )


def test_fixed_reply_only_for_a_single_register_user_call():
    artifact = {"fixed_reply": READBACK, "fixed_reply_reason": "readback"}
    one = [{"name": "register_user", "args": {}, "id": "c1"}]
    two = one + [{"name": "list_providers", "args": {}, "id": "c2"}]
    other = [{"name": "list_providers", "args": {}, "id": "c1"}]

    assert _fixed_reply_request(_state_with(one, artifact)) == ("readback", READBACK)
    assert _fixed_reply_request(_state_with(two, artifact)) is None
    assert _fixed_reply_request(_state_with(other, artifact)) is None
    assert _fixed_reply_request(_state_with(one, None)) is None
