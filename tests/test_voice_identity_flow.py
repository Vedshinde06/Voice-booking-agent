"""
End-to-end tests for the voice name/phone confirmation flow.

The full graph (chat_node <-> ToolNode) and BookingAgent.chat run for real.
Only the LLM, the doctor loader and the users HTTP API are faked, so no
database or network is touched.

The fake LLM follows the system prompt it is given: if the voice rules tell it
to read the name and phone back BEFORE calling register_user, it does so (this
is how the real model produced the duplicate readback). Otherwise it calls
register_user as soon as it has a name and phone, and speaks the readback only
when the register_user gate asks for one.
"""
import re
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.graph import create_booking_graph
from app.agents.state import BookingConversationState
from app.utils.consent import is_affirmation

READBACK_QUESTION = "Is that correct?"


def _group(digits: str) -> str:
    return f"{digits[:3]} {digits[3:6]} {digits[6:]}"


class PromptFollowingFakeLLM:
    """Deterministic stand-in for the chat model."""

    def __init__(self):
        self.name: str | None = None
        self.phone: str | None = None
        self.awaiting: str | None = None
        self.register_calls: list[dict] = []
        self._n = 0

    def _readback(self) -> AIMessage:
        return AIMessage(
            content=(
                f"Let me confirm: your name is {self.name} and your phone number is "
                f"{_group(self.phone)}. {READBACK_QUESTION}"
            )
        )

    def _call_register(self) -> AIMessage:
        self._n += 1
        args = {"name": self.name, "phone": self.phone}
        self.register_calls.append(args)
        return AIMessage(
            content="",
            tool_calls=[{"name": "register_user", "args": args, "id": f"call_{self._n}"}],
        )

    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        system = messages[0]
        assert isinstance(system, SystemMessage)
        self_readback_first = "before calling register_user" in system.content
        last = messages[-1]

        if isinstance(last, ToolMessage):
            if last.content.startswith("READBACK_REQUIRED"):
                return self._readback()
            if "registered" in last.content:
                return AIMessage(content="Thanks. Which doctor would you like to see?")
            return AIMessage(content="Sorry, could you repeat that?")

        assert isinstance(last, HumanMessage)
        text = last.content
        prev_ai = next(
            (m for m in reversed(messages[:-1]) if isinstance(m, AIMessage) and m.content),
            None,
        )
        after_readback = prev_ai is not None and READBACK_QUESTION in prev_ai.content

        m = re.search(r"I'?m ([A-Za-z]+(?: [A-Za-z]+)*), my number is ([\d ]+)", text)
        if m:
            self.name = m.group(1)
            self.phone = re.sub(r"\D", "", m.group(2))
            return self._readback() if self_readback_first else self._call_register()

        if after_readback and is_affirmation(text):
            return self._call_register()

        lowered = text.lower()
        if after_readback and lowered.startswith("no"):
            if "name" in lowered:
                self.awaiting = "name"
                return AIMessage(content="Sorry about that. What is your correct name?")
            if "number" in lowered:
                self.awaiting = "phone"
                return AIMessage(content="Sorry about that. What is your correct number?")
            return AIMessage(content="Which part is wrong, the name or the number?")

        if self.awaiting == "name":
            m = re.search(r"(?:it'?s|my name is) ([A-Za-z]+(?: [A-Za-z]+)*)", text, re.I)
            if m:
                self.name = m.group(1)  # change only the name, keep the phone
                self.awaiting = None
                return self._readback() if self_readback_first else self._call_register()

        return AIMessage(content="Sorry, I didn't catch that.")


class FakeUsersAPI:
    """Fake of the users endpoints that register_user calls."""

    def __init__(self):
        self.users: dict[str, dict] = {}
        self.created: list[dict] = []

    def client(self):
        api = self

        class _Resp:
            def __init__(self, status, body):
                self.status_code = status
                self.is_success = 200 <= status < 300
                self._body = body

            def json(self):
                return self._body

        class _Client:
            async def get(self, url):
                phone = url.rsplit("/", 1)[-1]
                if phone in api.users:
                    return _Resp(200, api.users[phone])
                return _Resp(404, {"detail": "not found"})

            async def post(self, url, json):
                user = {"id": len(api.users) + 1, "name": json["name"], "phone": json["phone"]}
                api.users[json["phone"]] = user
                api.created.append(user)
                return _Resp(201, user)

        @asynccontextmanager
        async def _cm():
            yield _Client()

        return _cm()


@pytest.fixture
def harness():
    fake_llm = PromptFollowingFakeLLM()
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


async def _final_state(session_id: str) -> BookingConversationState:
    snap = await graph_module.booking_graph.aget_state(
        {"configurable": {"thread_id": session_id}}
    )
    return BookingConversationState(**snap.values)


def _count_readbacks(replies: list[str]) -> int:
    return sum(READBACK_QUESTION in r for r in replies)


@pytest.mark.asyncio
async def test_voice_happy_path_exactly_one_readback(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-happy"
    replies = []

    r = await agent.chat("Hi, I'm Vedant Shinde, my number is 98765 43210.", session, channel="voice")
    replies.append(r["response"])
    # The caller keeps saying yes until registration completes (max 4 turns).
    for _ in range(4):
        state = await _final_state(session)
        if state.user_id is not None:
            break
        r = await agent.chat("Yes.", session, channel="voice")
        replies.append(r["response"])

    state = await _final_state(session)
    readbacks = _count_readbacks(replies)
    print(f"\nhappy-path readbacks heard by caller: {readbacks}")

    assert state.user_id is not None
    assert readbacks == 1, replies
    assert len(replies) == 2  # one readback, one "yes"
    # register_user was called as soon as the caller gave name + phone
    assert fake_llm.register_calls[0] == {"name": "Vedant Shinde", "phone": "9876543210"}
    assert api.created == [{"id": 1, "name": "Vedant Shinde", "phone": "9876543210"}]
    assert state.pending_identity is None
    assert replies[-1] == "Thanks. Which doctor would you like to see?"


@pytest.mark.asyncio
async def test_voice_wrong_name_one_correction_then_one_readback(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-wrong-name"
    replies = []

    for msg in [
        "Hi, I'm Vedant Shinde, my number is 98765 43210.",
        "No, wrong name.",
        "It's Vedanth Shinde.",
        "Yes.",
    ]:
        r = await agent.chat(msg, session, channel="voice")
        replies.append(r["response"])

    state = await _final_state(session)
    assert _count_readbacks(replies) == 2, replies  # first readback + one after the fix
    assert READBACK_QUESTION in replies[0]
    assert replies[1] == "Sorry about that. What is your correct name?"
    # The second readback has the new name and the unchanged phone
    assert "Vedanth Shinde" in replies[2] and "987 654 3210" in replies[2]
    assert READBACK_QUESTION in replies[2]
    assert replies[3] == "Thanks. Which doctor would you like to see?"
    # Only the corrected identity was saved, once
    assert api.created == [{"id": 1, "name": "Vedanth Shinde", "phone": "9876543210"}]
    assert state.user_id == 1
    assert state.pending_identity is None


@pytest.mark.asyncio
async def test_voice_confirmed_identity_never_read_back_again(harness):
    """After the caller confirmed, a later register_user call with the same
    phone registers silently (no new readback)."""
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-reconfirm"

    await agent.chat("Hi, I'm Vedant Shinde, my number is 98765 43210.", session, channel="voice")
    await agent.chat("Yes.", session, channel="voice")
    # Model gets the identity again later in the call (e.g. "book another")
    r = await agent.chat("Hi, I'm Vedant Shinde, my number is 98765 43210.", session, channel="voice")

    assert READBACK_QUESTION not in r["response"]
    assert r["response"] == "Thanks. Which doctor would you like to see?"
    assert len(api.created) == 1


@pytest.mark.asyncio
async def test_chat_channel_registers_immediately_without_readback(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "text-unchanged"

    r = await agent.chat("Hi, I'm Vedant Shinde, my number is 98765 43210.", session, channel="text")

    state = await _final_state(session)
    assert READBACK_QUESTION not in r["response"]
    assert r["response"] == "Thanks. Which doctor would you like to see?"
    assert state.user_id == 1
    assert state.pending_identity is None
    assert api.created == [{"id": 1, "name": "Vedant Shinde", "phone": "9876543210"}]
    tool_msgs = [m for m in state.messages if isinstance(m, ToolMessage)]
    assert [m.content for m in tool_msgs] == ["Thanks, Vedant Shinde! You're now registered."]
