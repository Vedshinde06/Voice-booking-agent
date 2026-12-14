"""
Voice slot offer: code speaks the first (up to 3) slots, no second model call.

When a voice step made exactly one check_availability call that returned
slots, and the caller did not name a time or time of day, the graph ends the
turn with a fixed sentence built from offered_slots. The full graph and
BookingAgent.chat run for real; only the model, the doctor loader, the
providers fetch and the availability backend are faked (no DB, no network).
"""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.graph import create_booking_graph
from app.agents.state import BookingConversationState
from app.services.doctor_cache import DoctorInfo
from app.utils.spoken import format_time_12h, mentions_time, speak_hhmm, spoken_day

IST = ZoneInfo("Asia/Kolkata")
QUESTION = "Which one works for you?"
MODEL_SLOT_REPLY = "MODEL: we have a few times, which suits you?"
MODEL_RECAP = "MODEL: Dr. Priya Shah, shall I book it?"
MODEL_OTHER = "MODEL: sorry, let me check that again."

DOCTORS = [DoctorInfo(id=1, name="Dr. Priya Shah", specialization="Physiotherapy",
                      service_id=1, service_name="Physiotherapy Session")]
PROVIDERS = [{"id": 1, "name": "Dr. Priya Shah", "specialization": "Physiotherapy",
              "service_id": 1, "service_name": "Physiotherapy Session"}]
THREE = [("09:00", "09:30"), ("09:30", "10:00"), ("14:30", "15:00")]


def _today():
    return datetime.now(IST).date()


def _slots(pairs):
    return SimpleNamespace(slots=[SimpleNamespace(start_time=s, end_time=e) for s, e in pairs])


class SlotFakeLLM:
    """Deterministic stand-in for the chat model on the date / slot steps."""

    def __init__(self, strict: bool = True, multi: bool = False):
        self.strict = strict  # off only where the model must speak the slot result
        self.multi = multi    # make two tool calls in one step
        self.calls = 0
        self._n = 0

    def _call(self, *calls):
        tool_calls = []
        for name, args in calls:
            self._n += 1
            tool_calls.append({"name": name, "args": args, "id": f"call_{self._n}"})
        return AIMessage(content="", tool_calls=tool_calls)

    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        self.calls += 1
        last = messages[-1]
        if isinstance(last, ToolMessage):
            artifact = last.artifact if isinstance(last.artifact, dict) else {}
            if self.strict and artifact.get("fixed_reply_reason") == "slot_offer":
                raise AssertionError("model asked to speak the slot list on the fixed path")
            if last.content.startswith("Available slots"):
                return AIMessage(content=MODEL_SLOT_REPLY)
            if last.content.startswith("Appointment recap"):
                return AIMessage(content=MODEL_RECAP)
            return AIMessage(content=MODEL_OTHER)

        assert isinstance(last, HumanMessage)
        text = last.content.lower()
        if "second one" in text:
            return self._call(("propose_booking", {"slot_number": 2}))
        if "tomorrow" in text:
            date_text = "tomorrow"
        elif "today" in text:
            date_text = "today"
        else:
            date_text = text.split()[-1]  # an ISO date at the end of the message
        check = ("check_availability", {"provider_id": 1, "date_text": date_text})
        if self.multi:
            return self._call(("list_providers", {}), check)
        return self._call(check)


@asynccontextmanager
async def _no_http():
    raise RuntimeError("no HTTP in tests")
    yield  # pragma: no cover


class Harness:
    def __init__(self, slots_mock, strict=True, multi=False):
        self.llm = SlotFakeLLM(strict=strict, multi=multi)
        self.availability = slots_mock
        self.agent = BookingAgent()

    async def seed(self, session):
        """A registered caller who has just been asked for a doctor."""
        await graph_module.booking_graph.aupdate_state(
            {"configurable": {"thread_id": session}},
            {
                "messages": [AIMessage(content="Which doctor would you like to see?")],
                "user_id": 1,
                "user_name": "Vedant Shinde",
                "user_phone": "9876543210",
                "channel": "voice",
                "turn_count": 3,
            },
            as_node="chat_node",
        )

    async def turn(self, message, session, channel="voice"):
        before = self.llm.calls
        reply = await self.agent.chat(message, session, channel=channel)
        return reply, self.llm.calls - before


@asynccontextmanager
async def _harness(slots_mock, strict=True, multi=False):
    h = Harness(slots_mock, strict=strict, multi=multi)
    original_graph = graph_module.booking_graph
    create_booking_graph(MemorySaver())
    try:
        with (
            patch("app.services.llm.client.get_llm_client", return_value=h.llm),
            patch("app.agents.graph.get_doctors", AsyncMock(return_value=DOCTORS)),
            patch("app.tools.booking_tools._fetch_providers", AsyncMock(return_value=PROVIDERS)),
            patch("app.tools.booking_tools.check_availability_backend", slots_mock),
            patch("app.tools.booking_tools.get_http_client", _no_http),
        ):
            yield h
    finally:
        graph_module.booking_graph = original_graph


async def _saved_state(session_id: str) -> BookingConversationState:
    snap = await graph_module.booking_graph.aget_state(
        {"configurable": {"thread_id": session_id}}
    )
    return BookingConversationState(**snap.values)


def _expected(day_words: str, times: str) -> str:
    return f"Here are the open times for {day_words}: {times}. {QUESTION}"


@pytest.mark.asyncio
async def test_date_only_one_model_call_and_exact_sentence():
    async with _harness(AsyncMock(return_value=_slots(THREE))) as h:
        await h.seed("slot-1")
        r, calls = await h.turn("Tomorrow.", "slot-1")

    assert calls == 1  # only the call that triggered check_availability
    assert r["response"] == _expected("tomorrow", "9:00 AM, 9:30 AM or 2:30 PM")
    assert r["end_call"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["today", "tomorrow", "later"])
async def test_day_wording(which):
    if which == "later":
        day = _today() + timedelta(days=5)
        message, words = f"On {day.isoformat()}", f"{day.strftime('%A')}, {day.day} {day.strftime('%B')}"
    else:
        message, words = which.capitalize() + ".", which
    async with _harness(AsyncMock(return_value=_slots(THREE))) as h:
        await h.seed(f"slot-day-{which}")
        r, calls = await h.turn(message, f"slot-day-{which}")

    assert calls == 1
    assert r["response"] == _expected(words, "9:00 AM, 9:30 AM or 2:30 PM")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pairs, spoken",
    [
        ([("10:30", "11:00")], "10:30 AM"),
        ([("10:30", "11:00"), ("12:00", "12:30")], "10:30 AM or 12:00 PM"),
        (THREE + [("16:00", "16:30"), ("17:00", "17:30")], "9:00 AM, 9:30 AM or 2:30 PM"),
    ],
    ids=["1-slot", "2-slots", "5-slots-3-spoken"],
)
async def test_slot_counts(pairs, spoken):
    async with _harness(AsyncMock(return_value=_slots(pairs))) as h:
        await h.seed("slot-count")
        r, calls = await h.turn("Tomorrow.", "slot-count")
        state = await _saved_state("slot-count")

    assert calls == 1
    assert r["response"] == _expected("tomorrow", spoken)
    assert len(state.offered_slots) == min(len(pairs), 3)


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["Tomorrow nine PM.", "Tomorrow morning."])
async def test_named_time_uses_model(message):
    async with _harness(AsyncMock(return_value=_slots(THREE)), strict=False) as h:
        await h.seed("slot-time")
        r, calls = await h.turn(message, "slot-time")

    assert calls == 2  # unchanged: check_availability, then the model's reply
    assert r["response"] == MODEL_SLOT_REPLY


@pytest.mark.asyncio
async def test_zero_slots_uses_model():
    async with _harness(AsyncMock(return_value=_slots([]))) as h:
        await h.seed("slot-zero")
        r, calls = await h.turn("Tomorrow.", "slot-zero")

    assert calls == 2
    assert r["response"] == MODEL_OTHER


@pytest.mark.asyncio
async def test_tool_error_uses_model():
    async with _harness(AsyncMock(side_effect=RuntimeError("backend down"))) as h:
        await h.seed("slot-error")
        r, calls = await h.turn("Tomorrow.", "slot-error")

    assert calls == 2
    assert r["response"] == MODEL_OTHER


@pytest.mark.asyncio
async def test_multiple_tool_calls_use_model():
    """list_providers then check_availability: the last result carries the slot
    artifact, so only the one-call rule keeps the model in the loop."""
    async with _harness(AsyncMock(return_value=_slots(THREE)), strict=False, multi=True) as h:
        await h.seed("slot-multi")
        r, calls = await h.turn("Tomorrow.", "slot-multi")
        state = await _saved_state("slot-multi")

    assert calls == 2
    assert r["response"] == MODEL_SLOT_REPLY
    last_tool = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert last_tool.content.startswith("Available slots")


@pytest.mark.asyncio
async def test_ai_message_in_history_and_offered_slots_unchanged():
    async with _harness(AsyncMock(return_value=_slots(THREE))) as h:
        await h.seed("slot-history")
        await h.turn("Tomorrow.", "slot-history")
        state = await _saved_state("slot-history")

    tail = state.messages[-4:]
    assert isinstance(tail[0], HumanMessage) and tail[0].content == "Tomorrow."
    assert isinstance(tail[1], AIMessage) and tail[1].tool_calls[0]["name"] == "check_availability"
    assert isinstance(tail[2], ToolMessage) and tail[2].content.startswith("Available slots")
    assert isinstance(tail[3], AIMessage)
    assert tail[3].content == _expected("tomorrow", "9:00 AM, 9:30 AM or 2:30 PM")
    assert not tail[3].tool_calls
    assert state.offered_slots == [{"start_time": s, "end_time": e} for s, e in THREE]
    assert state.date == _today() + timedelta(days=1)
    assert state.provider_id == 1 and state.selected_slot is None


@pytest.mark.asyncio
async def test_next_turn_second_one_picks_second_slot():
    async with _harness(AsyncMock(return_value=_slots(THREE))) as h:
        await h.seed("slot-next")
        await h.turn("Tomorrow.", "slot-next")
        r, calls = await h.turn("The second one.", "slot-next")
        state = await _saved_state("slot-next")

    assert calls == 2  # unchanged: propose_booking, then the model's recap
    assert r["response"] == MODEL_RECAP
    assert state.selected_slot == {"start_time": "09:30", "end_time": "10:00"}


@pytest.mark.asyncio
async def test_fake_model_fails_if_asked_to_speak_slot_list():
    """Guard for the guard: the strict fake raises on a slot_offer tool result."""
    llm = SlotFakeLLM()
    tool_msg = ToolMessage(
        content="Available slots for ...", tool_call_id="c1",
        artifact={"fixed_reply_reason": "slot_offer"},
    )
    with pytest.raises(AssertionError, match="slot list"):
        await llm.ainvoke_with_tools([tool_msg])


@pytest.mark.asyncio
async def test_chat_channel_unchanged():
    async with _harness(AsyncMock(return_value=_slots(THREE))) as h:
        await h.seed("slot-chat")
        r, calls = await h.turn("Tomorrow.", "slot-chat", channel="text")
        state = await _saved_state("slot-chat")

    assert calls == 2
    assert r["response"] == MODEL_SLOT_REPLY
    last_tool = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert last_tool.artifact is None


@pytest.mark.asyncio
async def test_log_line_has_no_personal_data(caplog):
    caplog.set_level(logging.INFO, logger="app.agents.graph")
    async with _harness(AsyncMock(return_value=_slots(THREE))) as h:
        await h.seed("slot-log")
        await h.turn("Tomorrow.", "slot-log")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert lines == ["fixed reply, model call skipped, reason=slot_offer"]
    for line in lines:
        assert "Vedant" not in line and "Shinde" not in line
        assert not any(ch.isdigit() for ch in line)


@pytest.mark.parametrize(
    "text",
    ["tomorrow nine PM", "9 PM", "9pm", "at 9 p.m.", "nine thirty", "ten-thirty",
     "at 5", "five o'clock", "around ten", "10:30", "tomorrow morning",
     "in the afternoon", "evening please", "at noon", "after lunch", "tonight",
     "the earliest you have", "something late"],
)
def test_mentions_time_true(text):
    assert mentions_time(text)


@pytest.mark.parametrize(
    "text",
    ["Tomorrow.", "today", "next Monday", "the 15th of December", "December 15",
     "day after tomorrow", "2026-12-18", "15/12", "yes please", "the skin doctor"],
)
def test_mentions_time_false(text):
    assert not mentions_time(text)


def test_spoken_helpers():
    assert [format_time_12h(h, m) for h, m in [(0, 5), (9, 0), (12, 0), (14, 30)]] == [
        "12:05 AM", "9:00 AM", "12:00 PM", "2:30 PM"
    ]
    assert speak_hhmm("09:30") == "9:30 AM" and speak_hhmm("bad") is None
    today = _today()
    assert spoken_day(today, today) == "today"
    assert spoken_day(today + timedelta(days=1), today) == "tomorrow"
    later = today + timedelta(days=9)
    assert spoken_day(later, today) == f"{later.strftime('%A')}, {later.day} {later.strftime('%B')}"
