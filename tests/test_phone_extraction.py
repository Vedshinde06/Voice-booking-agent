"""
Voice phone digits extracted and validated in code (no live model, no database).

The full graph (chat_node <-> ToolNode) and BookingAgent.chat run for real.
The LLM, the doctor loader and the users HTTP API are faked.

The fake model is deliberately sloppy about digits, the way a real model can
be: it takes every numeric character in the message and pads it with zeros
or cuts it to 10. Code must override it: register_user only ever runs with
the 10-digit number extracted in code, and never runs without one.
"""
import logging
import re
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.graph import _enforce_code_phone, create_booking_graph
from app.agents.state import BookingConversationState
from app.utils.consent import is_affirmation
from app.utils.phone import extract_digits, normalize_phone

READBACK_QUESTION = "Is that correct?"
CODE_LINE = re.compile(r"Caller's phone, extracted by code: (\d+)\.")
HEARD_LINE = re.compile(r"Heard (\d+) digits\. Ask the caller to say the full 10-digit number again\.")
NAME = "Asha Rao"


# --- 1. extract_digits ---------------------------------------------------------

@pytest.mark.parametrize(
    "text,expected",
    [
        # plain 10 digits
        ("9876543210", "9876543210"),
        # spaced / dashed / commas
        ("98765 43210", "9876543210"),
        ("987-654-3210", "9876543210"),
        ("987 654 3210", "9876543210"),
        ("98765, 43210", "9876543210"),
        # non-digit words are ignored
        ("my number is 98765 43210 okay", "9876543210"),
        ("Oh, my number is 98765 43210", "9876543210"),
        # spoken digit words, zero / oh / o
        ("nine eight seven six five four three two one zero", "9876543210"),
        ("nine eight seven six five four three two one oh", "9876543210"),
        ("nine eight seven six five four three two one o", "9876543210"),
        ("oh oh seven", "007"),
        # double / triple
        ("double nine eight seven six five four three two one", "9987654321"),
        ("nine eight triple five four three two one zero", "9855543210"),
        ("double 9 876 543 21", "9987654321"),
        # +91 / 91 / 0 prefix, stripped only when 10 digits are left
        ("+91 98765 43210", "9876543210"),
        ("91 98765 43210", "9876543210"),
        ("plus nine one 98765 43210", "9876543210"),
        ("0 98765 43210", "9876543210"),
        ("09876543210", "9876543210"),
        # prefix NOT stripped when it would not leave exactly 10
        ("91 98765 4321", "91987654321"),
        ("0 98765 4321", "0987654321"),
    ],
)
def test_extract_digits(text, expected):
    assert extract_digits(text) == expected


@pytest.mark.parametrize(
    "text",
    ["2 PM", "at 2 pm", "2pm", "2 p.m.", "two pm", "15th December", "the 1st", "3 o'clock", "", "hello"],
)
def test_times_and_dates_are_not_phone_digits(text):
    assert extract_digits(text) == ""


def test_normalize_phone():
    assert normalize_phone("9876543210") == ("9876543210", 10)
    assert normalize_phone("987654321") == (None, 9)
    assert normalize_phone("98765432100") == (None, 11)
    assert normalize_phone("") == (None, 0)


def test_real_case_nine_digits_never_become_ten():
    digits = extract_digits("my number is 98765 4321")
    assert digits == "987654321"
    assert normalize_phone(digits) == (None, 9)


def test_real_case_eleven_digits_never_cut_to_ten():
    digits = extract_digits("98765 432100")
    assert digits == "98765432100"
    assert normalize_phone(digits) == (None, 11)


# --- graph-level enforcement (unit) ----------------------------------------------

def _register_call(phone):
    return AIMessage(
        content="",
        tool_calls=[{"name": "register_user", "args": {"name": NAME, "phone": phone}, "id": "c1"}],
    )


def test_enforce_rewrites_model_phone_and_warns(caplog):
    with caplog.at_level(logging.WARNING):
        out = _enforce_code_phone(_register_call("9876543200"), "9876543210", 10)
    assert out.tool_calls[0]["args"]["phone"] == "9876543210"
    assert "register_user phone corrected" in caplog.text
    assert "9876543200" not in caplog.text and "9876543210" not in caplog.text  # no digits logged


def test_enforce_keeps_matching_phone():
    msg = _register_call("987 654 3210")
    assert _enforce_code_phone(msg, "9876543210", 10) is msg


def test_enforce_blocks_register_without_code_phone():
    out = _enforce_code_phone(_register_call("9876543210"), None, 9)
    assert not out.tool_calls
    assert "9 digits" in out.content and "10-digit" in out.content


# --- end-to-end harness ----------------------------------------------------------

class SloppyFakeLLM:
    """Calls register_user with whatever digits it scrapes, padded/cut to 10."""

    def __init__(self):
        self.phone: str | None = None
        self.register_calls: list[dict] = []
        self.system_prompts: list[str] = []
        self._n = 0

    def _call_register(self) -> AIMessage:
        self._n += 1
        args = {"name": NAME, "phone": self.phone}
        self.register_calls.append(dict(args))
        return AIMessage(
            content="",
            tool_calls=[{"name": "register_user", "args": args, "id": f"call_{self._n}"}],
        )

    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        assert isinstance(messages[0], SystemMessage)
        self.system_prompts.append(messages[0].content)
        last = messages[-1]

        if isinstance(last, ToolMessage):
            if last.content.startswith("READBACK_REQUIRED"):
                return AIMessage(content=re.search(r'Say exactly: "(.+?)"', last.content).group(1))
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

        if after_readback and is_affirmation(text):
            return self._call_register()

        raw = re.sub(r"\D", "", text)
        if raw:
            self.phone = (raw + "0" * 10)[:10]  # the sloppy part: pad or cut
            return self._call_register()
        if re.search(r"\b(zero|oh|one|two|three|four|five|six|seven|eight|nine)\b", text, re.I):
            self.phone = "1111111111"  # model can't read words: makes something up
            return self._call_register()
        if after_readback and text.lower().startswith("no"):
            return AIMessage(content="Sorry about that. What is the correct number?")
        return AIMessage(content="Sure, what is your name and 10-digit phone number?")


class FakeUsersAPI:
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
    fake_llm = SloppyFakeLLM()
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


async def _state(session_id: str) -> BookingConversationState:
    snap = await graph_module.booking_graph.aget_state({"configurable": {"thread_id": session_id}})
    return BookingConversationState(**snap.values)


def _register_tool_msgs(state: BookingConversationState) -> list[str]:
    return [m.content for m in state.messages if isinstance(m, ToolMessage)]


async def _say(agent, session, *messages, channel="voice"):
    replies = []
    for msg in messages:
        r = await agent.chat(msg, session, channel=channel)
        replies.append(r["response"])
    return replies


async def _assert_registered_with(agent, session, api, phone, replies):
    """The readback carries the code number and a yes registers exactly it."""
    grouped = f"{phone[:3]} {phone[3:6]} {phone[6:]}"
    assert READBACK_QUESTION in replies[-1] and grouped in replies[-1], replies
    replies += await _say(agent, session, "Yes.")
    state = await _state(session)
    assert replies[-1] == "Thanks. Which doctor would you like to see?"
    assert api.created == [{"id": 1, "name": NAME, "phone": phone}]
    assert state.user_phone == phone
    # buffer cleared after a successful register
    assert state.phone_digit_buffer == "" and state.extracted_phone is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "said,phone",
    [
        ("I'm Asha Rao, my number is 9876543210", "9876543210"),
        ("I'm Asha Rao, my number is 98765 43210", "9876543210"),
        ("I'm Asha Rao, my number is 987-654-3210", "9876543210"),
        ("I'm Asha Rao, nine eight seven six five four three two one oh", "9876543210"),
        ("I'm Asha Rao, double nine eight seven six five four three two one", "9987654321"),
        ("I'm Asha Rao, nine eight triple five four three two one zero", "9855543210"),
        ("I'm Asha Rao, my number is +91 98765 43210", "9876543210"),
        ("I'm Asha Rao, my number is 0 98765 43210", "9876543210"),
    ],
)
async def test_voice_ten_digits_registers_with_code_number(harness, said, phone):
    fake_llm, api = harness
    agent = BookingAgent()
    session = f"voice-ok-{abs(hash(said))}"

    replies = await _say(agent, session, said)
    assert f"Caller's phone, extracted by code: {phone}." in fake_llm.system_prompts[0]
    await _assert_registered_with(agent, session, api, phone, replies)


@pytest.mark.asyncio
async def test_real_case_voice_nine_digits_asks_again_no_register(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-9"

    replies = await _say(agent, session, "I'm Asha Rao, my number is 98765 4321")
    state = await _state(session)

    # the sloppy model padded 9 digits to "9876543210"; code refused it
    assert fake_llm.register_calls == [{"name": NAME, "phone": "9876543210"}]
    assert HEARD_LINE.search(fake_llm.system_prompts[0]).group(1) == "9"
    assert replies == ["Sorry, I heard 9 digits. Could you please say your full 10-digit phone number again?"]
    assert _register_tool_msgs(state) == []  # register_user never ran
    assert state.pending_identity is None and state.extracted_phone is None
    assert api.created == []
    assert state.phone_digit_buffer == "987654321"

    # caller repeats the full number: it replaces the 9 partial digits
    replies += await _say(agent, session, "98765 43210")
    await _assert_registered_with(agent, session, api, "9876543210", replies)


@pytest.mark.asyncio
async def test_real_case_voice_eleven_digits_asks_again_never_cut(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-11"

    replies = await _say(agent, session, "I'm Asha Rao, my number is 98765 432100")
    state = await _state(session)

    # the sloppy model cut 11 digits to "9876543210"; code refused it
    assert fake_llm.register_calls == [{"name": NAME, "phone": "9876543210"}]
    assert HEARD_LINE.search(fake_llm.system_prompts[0]).group(1) == "11"
    assert replies == ["Sorry, I heard 11 digits. Could you please say your full 10-digit phone number again?"]
    assert _register_tool_msgs(state) == []
    assert api.created == []
    assert state.phone_digit_buffer == ""  # cleared when over 10
    assert state.extracted_phone is None


@pytest.mark.asyncio
async def test_voice_chunked_five_plus_five_is_joined(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-chunks"

    replies = await _say(agent, session, "I'm Asha Rao, my number is 98765")
    assert replies[-1] == "Sorry, I heard 5 digits. Could you please say your full 10-digit phone number again?"
    assert (await _state(session)).phone_digit_buffer == "98765"

    replies += await _say(agent, session, "43210")
    # the model guessed "4321000000"; code rewrote it to the joined number
    assert fake_llm.register_calls[-1]["phone"] == "4321000000"
    assert CODE_LINE.search(fake_llm.system_prompts[-1]).group(1) == "9876543210"
    await _assert_registered_with(agent, session, api, "9876543210", replies)


@pytest.mark.asyncio
async def test_voice_chunked_totalling_eleven_asks_again(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-chunks-11"

    replies = await _say(agent, session, "I'm Asha Rao, my number is 98765", "432100")
    state = await _state(session)

    assert replies[-1] == "Sorry, I heard 11 digits. Could you please say your full 10-digit phone number again?"
    assert HEARD_LINE.search(fake_llm.system_prompts[-1]).group(1) == "11"
    assert _register_tool_msgs(state) == []
    assert api.created == []
    assert state.phone_digit_buffer == "" and state.extracted_phone is None


@pytest.mark.asyncio
async def test_voice_correction_with_digits_replaces_old_number(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-correct"

    replies = await _say(
        agent, session,
        "I'm Asha Rao, my number is 98765 43210",
        "No, it's 91234 56789",
    )
    state = await _state(session)
    assert "912 345 6789" in replies[-1] and READBACK_QUESTION in replies[-1]
    assert state.extracted_phone == "9123456789"
    assert state.pending_identity["phone"] == "9123456789"
    await _assert_registered_with(agent, session, api, "9123456789", replies)


@pytest.mark.asyncio
async def test_voice_correction_in_two_turns_replaces_old_number(harness):
    """'No, wrong number' drops the old number; the next one fully replaces it."""
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-correct-2"

    replies = await _say(agent, session, "I'm Asha Rao, my number is 98765 43210", "No, wrong number.")
    state = await _state(session)
    assert replies[-1] == "Sorry about that. What is the correct number?"
    assert state.extracted_phone is None and state.phone_digit_buffer == ""

    # caller gives the new number in two chunks: nothing of the old one is kept
    replies += await _say(agent, session, "91234", "56789")
    await _assert_registered_with(agent, session, api, "9123456789", replies)


@pytest.mark.asyncio
async def test_voice_time_and_date_after_registration_are_not_phone(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "voice-time"

    replies = await _say(agent, session, "I'm Asha Rao, my number is 98765 43210")
    await _assert_registered_with(agent, session, api, "9876543210", replies)

    n_prompts = len(fake_llm.system_prompts)
    await _say(agent, session, "December 15 at 2 PM")
    state = await _state(session)
    for prompt in fake_llm.system_prompts[n_prompts:]:
        assert not CODE_LINE.search(prompt) and not HEARD_LINE.search(prompt)
    assert state.phone_digit_buffer == "" and state.extracted_phone is None
    assert state.user_phone == "9876543210"


@pytest.mark.asyncio
async def test_chat_channel_unchanged(harness):
    fake_llm, api = harness
    agent = BookingAgent()
    session = "text-unchanged"

    r = await agent.chat("I'm Asha Rao, my number is 98765 43210", session, channel="text")
    state = await _state(session)

    assert r["response"] == "Thanks. Which doctor would you like to see?"
    assert api.created == [{"id": 1, "name": NAME, "phone": "9876543210"}]
    for prompt in fake_llm.system_prompts:
        assert not CODE_LINE.search(prompt) and not HEARD_LINE.search(prompt)
        assert "Phone digits are heard by code" not in prompt
    assert state.phone_digits_heard == 0 and state.pending_identity is None
