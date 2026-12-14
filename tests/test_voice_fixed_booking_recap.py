"""
Voice booking recap: code speaks the recap after propose_booking, no second model call.

When a voice step made exactly one propose_booking call that stored a proposal,
the graph ends the turn with "Just to confirm, shall I book <Dr. Name> for
<day> at <time>? Please say yes." built from that proposal. The proposal state
and the confirm guards (later turn + affirmation) are unchanged. The full graph
and BookingAgent.chat run for real; only the model, the doctor loader, the
providers fetch, the availability/booking backends and the HTTP name lookups
are faked (no DB, no network).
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

IST = ZoneInfo("Asia/Kolkata")
MODEL_RECAP = "MODEL: Dr. Priya Shah at that time, shall I book it?"
MODEL_BOOKED = "MODEL: booked, pending the doctor's approval."
MODEL_OTHER = "MODEL: sorry, let me check that."

DOCTORS = [DoctorInfo(id=1, name="Dr. Priya Shah", specialization="Physiotherapy",
                      service_id=1, service_name="Physiotherapy Session")]
PROVIDERS = [{"id": 1, "name": "Dr. Priya Shah", "specialization": "Physiotherapy",
              "service_id": 1, "service_name": "Physiotherapy Session"}]
SLOTS = SimpleNamespace(slots=[
    SimpleNamespace(start_time="09:00", end_time="09:30"),
    SimpleNamespace(start_time="10:30", end_time="11:00"),
    SimpleNamespace(start_time="14:30", end_time="15:00"),
])


def _today():
    return datetime.now(IST).date()


def _recap(day_words: str, time_words: str = "10:30 AM") -> str:
    return f"Just to confirm, shall I book Dr. Priya Shah for {day_words} at {time_words}? Please say yes."


class RecapFakeLLM:
    """Deterministic stand-in for the chat model on the date / pick / confirm steps."""

    def __init__(self, strict: bool = True):
        self.strict = strict  # off only where the model must speak the recap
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
            if self.strict and artifact.get("fixed_reply_reason") == "booking_recap":
                raise AssertionError("model asked to speak the booking recap on the fixed path")
            if last.content.startswith("Appointment recap"):
                return AIMessage(content=MODEL_RECAP)
            if last.content.startswith("Booking created"):
                return AIMessage(content=MODEL_BOOKED)
            return AIMessage(content=MODEL_OTHER)

        assert isinstance(last, HumanMessage)
        text = last.content.lower()
        if "and book it now" in text:  # one step proposing and confirming at once
            return self._call(("propose_booking", {"slot_number": 2}), ("confirm_booking", {}))
        if "ninth one" in text:
            return self._call(("propose_booking", {"slot_number": 9}))
        if "second one" in text:
            return self._call(("propose_booking", {"slot_number": 2}))
        if text.startswith("yes") or text.startswith("no"):
            # Always tries to confirm: the tool's own guards must decide.
            return self._call(("confirm_booking", {}))
        date_text = "tomorrow" if "tomorrow" in text else "today" if "today" in text else text.split()[-1]
        return self._call(("check_availability", {"provider_id": 1, "date_text": date_text}))


class FakeHTTP:
    """Provider/service name lookups used by propose_booking and confirm_booking."""

    def __init__(self, provider_ok: bool = True):
        self.provider_ok = provider_ok

    def client(self):
        fake = self

        class _Resp:
            def __init__(self, status, body):
                self.status_code = status
                self.is_success = 200 <= status < 300
                self._body = body

            def json(self):
                return self._body

        class _Client:
            async def get(self, url):
                if url.startswith("/providers/"):
                    if not fake.provider_ok:
                        return _Resp(500, {"detail": "down"})
                    return _Resp(200, {"name": "Dr. Priya Shah", "specialization": "Physiotherapy"})
                if url.startswith("/services/"):
                    return _Resp(200, {"name": "Physiotherapy Session"})
                return _Resp(404, {"detail": "not found"})

        @asynccontextmanager
        async def _cm():
            yield _Client()

        return _cm()


def _booking(request):
    return SimpleNamespace(
        appointment_id=42, provider_id=request.provider_id, service_id=request.service_id,
        start_time=request.start_time, end_time=request.end_time, status="pending",
    )


class Harness:
    def __init__(self, strict=True, provider_ok=True):
        self.llm = RecapFakeLLM(strict=strict)
        self.http = FakeHTTP(provider_ok=provider_ok)
        self.create_booking = AsyncMock(side_effect=_booking)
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
async def _harness(strict=True, provider_ok=True):
    h = Harness(strict=strict, provider_ok=provider_ok)
    original_graph = graph_module.booking_graph
    create_booking_graph(MemorySaver())
    try:
        with (
            patch("app.services.llm.client.get_llm_client", return_value=h.llm),
            patch("app.agents.graph.get_doctors", AsyncMock(return_value=DOCTORS)),
            patch("app.tools.booking_tools._fetch_providers", AsyncMock(return_value=PROVIDERS)),
            patch("app.tools.booking_tools.check_availability_backend", AsyncMock(return_value=SLOTS)),
            patch("app.tools.booking_tools.create_booking_backend", h.create_booking),
            patch("app.tools.booking_tools.get_http_client", h.http.client),
        ):
            yield h
    finally:
        graph_module.booking_graph = original_graph


async def _saved_state(session_id: str) -> BookingConversationState:
    snap = await graph_module.booking_graph.aget_state(
        {"configurable": {"thread_id": session_id}}
    )
    return BookingConversationState(**snap.values)


async def _to_recap(h, session, date_message="Tomorrow.", pick="The second one."):
    await h.seed(session)
    await h.turn(date_message, session)  # fixed slot offer (no model reply call)
    return await h.turn(pick, session)


@pytest.mark.asyncio
async def test_slot_pick_one_model_call_and_exact_sentence():
    async with _harness() as h:
        r, calls = await _to_recap(h, "recap-1")
        state = await _saved_state("recap-1")

    assert calls == 1  # only the call that triggered propose_booking
    assert r["response"] == _recap("tomorrow")
    assert r["end_call"] is False
    # Proposal state exactly as the tool sets it today
    assert state.selected_slot == {"start_time": "10:30", "end_time": "11:00"}
    assert state.proposed_at_turn == state.turn_count
    assert state.booking is None


@pytest.mark.asyncio
async def test_fake_model_fails_if_asked_to_speak_recap():
    llm = RecapFakeLLM()
    tool_msg = ToolMessage(
        content="Appointment recap: ...", tool_call_id="c1",
        artifact={"fixed_reply_reason": "booking_recap"},
    )
    with pytest.raises(AssertionError, match="booking recap"):
        await llm.ainvoke_with_tools([tool_msg])


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["today", "tomorrow", "later"])
async def test_day_wording(which):
    if which == "later":
        day = _today() + timedelta(days=6)
        message = f"On {day.isoformat()}"
        words = f"{day.strftime('%A')}, {day.day} {day.strftime('%B')}"
    else:
        message, words = which.capitalize() + ".", which
    async with _harness() as h:
        r, calls = await _to_recap(h, f"recap-day-{which}", date_message=message)

    assert calls == 1
    assert r["response"] == _recap(words)


@pytest.mark.asyncio
async def test_recap_ai_message_in_saved_history():
    async with _harness() as h:
        await _to_recap(h, "recap-history")
        state = await _saved_state("recap-history")

    tail = state.messages[-4:]
    assert isinstance(tail[0], HumanMessage) and tail[0].content == "The second one."
    assert isinstance(tail[1], AIMessage) and tail[1].tool_calls[0]["name"] == "propose_booking"
    assert isinstance(tail[2], ToolMessage) and tail[2].content.startswith("Appointment recap")
    assert isinstance(tail[3], AIMessage) and tail[3].content == _recap("tomorrow")
    assert not tail[3].tool_calls


@pytest.mark.asyncio
async def test_confirm_cannot_run_in_the_proposal_turn():
    """The fixed recap ends the turn: no confirm_booking, no booking, nothing created."""
    async with _harness() as h:
        await _to_recap(h, "recap-same-turn")
        state = await _saved_state("recap-same-turn")

    names = [tc["name"] for m in state.messages if isinstance(m, AIMessage) for tc in m.tool_calls]
    assert "confirm_booking" not in names
    assert state.booking is None
    h.create_booking.assert_not_called()


@pytest.mark.asyncio
async def test_propose_and_confirm_in_one_step_uses_model_and_does_not_book():
    """Two tool calls in one step: the model stays in the loop and the confirm guard blocks."""
    async with _harness(strict=False) as h:
        await h.seed("recap-multi")
        await h.turn("Tomorrow.", "recap-multi")
        r, calls = await h.turn("The second one and book it now.", "recap-multi")
        state = await _saved_state("recap-multi")

    assert calls == 2
    assert r["response"] == MODEL_OTHER  # the model explains the confirm error
    confirm_result = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert confirm_result.content.startswith("ERROR")
    assert state.booking is None
    h.create_booking.assert_not_called()


@pytest.mark.asyncio
async def test_yes_on_next_turn_confirms_as_before():
    async with _harness() as h:
        await _to_recap(h, "recap-yes")
        r, calls = await h.turn("Yes.", "recap-yes")

    # Updated for the fixed booking confirmation: the confirm turn is now one
    # model call (confirm_booking) and code speaks the confirmation.
    assert calls == 1
    assert r["response"] == (
        "You're booked with Dr. Priya Shah for tomorrow at 10:30 AM. It's pending "
        "the doctor's approval. Is there anything else I can help you with?"
    )
    assert r["booking"]["appointment_id"] == 42
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_non_affirmation_on_next_turn_does_not_confirm():
    async with _harness() as h:
        await _to_recap(h, "recap-no")
        r, calls = await h.turn("No, change the time.", "recap-no")
        state = await _saved_state("recap-no")

    assert calls == 2
    assert r["response"] == MODEL_OTHER
    assert r["booking"] is None
    confirm_result = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert "not clearly said yes" in confirm_result.content
    assert state.selected_slot == {"start_time": "10:30", "end_time": "11:00"}
    h.create_booking.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_slot_number_uses_model():
    async with _harness() as h:
        r, calls = await _to_recap(h, "recap-invalid", pick="The ninth one.")
        state = await _saved_state("recap-invalid")

    assert calls == 2
    assert r["response"] == MODEL_OTHER
    assert state.selected_slot is None


@pytest.mark.asyncio
async def test_no_offered_slots_error_uses_model():
    """Picking before any availability check: propose_booking errors."""
    async with _harness() as h:
        await h.seed("recap-noslots")
        r, calls = await h.turn("The second one.", "recap-noslots")

    assert calls == 2
    assert r["response"] == MODEL_OTHER


@pytest.mark.asyncio
async def test_missing_doctor_name_uses_model():
    """Name lookup fails, so the tool falls back to 'the doctor': the model speaks."""
    async with _harness(strict=False, provider_ok=False) as h:
        r, calls = await _to_recap(h, "recap-noname")
        state = await _saved_state("recap-noname")

    assert calls == 2
    assert r["response"] == MODEL_RECAP
    assert state.selected_slot == {"start_time": "10:30", "end_time": "11:00"}


@pytest.mark.asyncio
async def test_chat_channel_unchanged():
    async with _harness() as h:
        await h.seed("recap-chat")
        await h.turn("Tomorrow.", "recap-chat", channel="text")
        r, calls = await h.turn("The second one.", "recap-chat", channel="text")
        state = await _saved_state("recap-chat")

    assert calls == 2
    assert r["response"] == MODEL_RECAP
    last_tool = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert last_tool.artifact is None


@pytest.mark.asyncio
async def test_log_line_has_no_personal_data(caplog):
    caplog.set_level(logging.INFO, logger="app.agents.graph")
    async with _harness() as h:
        await _to_recap(h, "recap-log")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert "fixed reply, model call skipped, reason=booking_recap" in lines
    for line in lines:
        assert "Vedant" not in line and "Shinde" not in line and "Priya" not in line
        assert not any(ch.isdigit() for ch in line)
