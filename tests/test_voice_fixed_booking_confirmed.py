"""
Voice booking confirmation: code speaks it after confirm_booking succeeds.

"You're booked with <Dr. Name> for <day> at <time>. It's pending the doctor's
approval. Is there anything else I can help you with?" -- no second model call.
Everything that follows a booking still happens (awaiting_anything_else,
booking_summary, booked_this_call, the end_call path). The confirm guards
(later turn + affirmation) are unchanged. Reuses the booking-recap harness:
fake model, faked backends, no DB.
"""
import logging
from datetime import timedelta

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agents.graph import VOICE_GOODBYE_TEXT
from app.core.http_client import BackendAPIError
from tests.test_voice_fixed_booking_recap import (
    MODEL_BOOKED,
    MODEL_OTHER,
    _harness,
    _saved_state,
    _to_recap,
    _today,
)

QUESTION = "Is there anything else I can help you with?"


def _confirmed(day_words: str, time_words: str = "10:30 AM") -> str:
    return (
        f"You're booked with Dr. Priya Shah for {day_words} at {time_words}. "
        f"It's pending the doctor's approval. {QUESTION}"
    )


def _guard(h, strict=True, multi_on_yes=False):
    """Wrap the fake model: fail if asked to speak the fixed confirmation;
    optionally make the 'yes' step call two tools."""
    original = h.llm.ainvoke_with_tools

    async def guarded(messages, operation="chat_with_tools"):
        last = messages[-1]
        if strict and isinstance(last, ToolMessage) and isinstance(last.artifact, dict):
            if last.artifact.get("fixed_reply_reason") == "booking_confirmed":
                h.llm.calls += 1
                raise AssertionError("model asked to speak the booking confirmation")
        if multi_on_yes and isinstance(last, HumanMessage) and last.content == "Yes.":
            h.llm.calls += 1
            return AIMessage(content="", tool_calls=[
                {"name": "list_providers", "args": {}, "id": "multi_1"},
                {"name": "confirm_booking", "args": {}, "id": "multi_2"},
            ])
        return await original(messages, operation)

    h.llm.ainvoke_with_tools = guarded


async def _book(h, session, date_message="Tomorrow."):
    await _to_recap(h, session, date_message=date_message)
    return await h.turn("Yes.", session)


@pytest.mark.asyncio
async def test_yes_turn_one_model_call_and_exact_sentence():
    async with _harness() as h:
        _guard(h)
        r, calls = await _book(h, "conf-1")

    assert calls == 1  # only the call that decided to use confirm_booking
    assert r["response"] == _confirmed("tomorrow")
    assert r["response"].count("anything else") == 1  # not appended twice
    assert r["booking"]["appointment_id"] == 42
    assert r["end_call"] is False
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_fake_model_fails_if_asked_to_speak_confirmation():
    async with _harness() as h:
        _guard(h)
        tool_msg = ToolMessage(
            content="Booking created: appointment_id=42.", tool_call_id="c1",
            artifact={"fixed_reply_reason": "booking_confirmed"},
        )
        with pytest.raises(AssertionError, match="booking confirmation"):
            await h.llm.ainvoke_with_tools([tool_msg])


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["today", "tomorrow", "later"])
async def test_day_wording(which):
    if which == "later":
        day = _today() + timedelta(days=4)
        message = f"On {day.isoformat()}"
        words = f"{day.strftime('%A')}, {day.day} {day.strftime('%B')}"
    else:
        message, words = which.capitalize() + ".", which
    async with _harness() as h:
        _guard(h)
        r, calls = await _book(h, f"conf-day-{which}", date_message=message)

    assert calls == 1
    assert r["response"] == _confirmed(words)


@pytest.mark.asyncio
async def test_state_after_fixed_confirmation():
    async with _harness() as h:
        _guard(h)
        await _book(h, "conf-state")
        state = await _saved_state("conf-state")

    assert state.awaiting_anything_else is True
    assert state.booked_this_call is True
    assert state.booking_summary == {
        "provider_name": "Dr. Priya Shah",
        "date": (_today() + timedelta(days=1)).isoformat(),
        "start_time": "10:30",
        "status": "pending",
    }
    assert isinstance(state.messages[-1], AIMessage)
    assert state.messages[-1].content == _confirmed("tomorrow")
    assert not state.messages[-1].tool_calls


@pytest.mark.asyncio
async def test_no_thanks_goodbye_then_ends_the_call():
    async with _harness() as h:
        _guard(h)
        await _book(h, "conf-bye")
        r, calls = await h.turn("No thanks, goodbye.", "conf-bye")

    assert calls == 0
    assert r["response"] == VOICE_GOODBYE_TEXT
    assert r["end_call"] is True


@pytest.mark.asyncio
async def test_plain_yes_afterwards_gets_the_restate():
    async with _harness() as h:
        _guard(h)
        await _book(h, "conf-restate")
        r, calls = await h.turn("Yes.", "conf-restate")

    assert calls == 0
    assert r["response"] == (
        "Your appointment with Dr. Priya Shah for tomorrow at 10:30 AM is booked and "
        "pending the doctor's approval. What else can I help you with?"
    )
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_slot_taken_uses_model():
    async with _harness() as h:
        _guard(h)
        h.create_booking.side_effect = BackendAPIError(409, "Selected time slot is no longer available.")
        r, calls = await _book(h, "conf-taken")
        state = await _saved_state("conf-taken")

    assert calls == 2  # unchanged: confirm_booking, then the model explains
    assert r["response"] == MODEL_OTHER
    assert r["booking"] is None
    last_tool = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert "just taken" in last_tool.content and last_tool.artifact is None
    assert state.booked_this_call is False and state.booking_summary is None


@pytest.mark.asyncio
async def test_other_failure_uses_model():
    async with _harness() as h:
        _guard(h)
        h.create_booking.side_effect = RuntimeError("database down")
        r, calls = await _book(h, "conf-fail")
        state = await _saved_state("conf-fail")

    assert calls == 2
    assert r["response"] == MODEL_OTHER
    assert state.booked_this_call is False


@pytest.mark.asyncio
async def test_missing_doctor_name_uses_model():
    """Name lookups fail: the summary says 'Unknown', so the model speaks as today."""
    async with _harness(strict=False, provider_ok=False) as h:
        _guard(h, strict=False)
        r, calls = await _book(h, "conf-noname")
        state = await _saved_state("conf-noname")

    assert calls == 2
    assert r["response"] == f"{MODEL_BOOKED} {QUESTION}"  # existing append, once
    assert state.awaiting_anything_else is True
    assert state.booked_this_call is True


@pytest.mark.asyncio
async def test_multi_tool_step_uses_model():
    async with _harness() as h:
        _guard(h, strict=False, multi_on_yes=True)
        r, calls = await _book(h, "conf-multi")
        state = await _saved_state("conf-multi")

    assert calls == 2
    assert r["response"] == f"{MODEL_BOOKED} {QUESTION}"
    assert r["response"].count("anything else") == 1
    assert state.awaiting_anything_else is True
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_confirm_cannot_run_in_the_proposal_turn():
    async with _harness() as h:
        _guard(h)
        await _to_recap(h, "conf-same-turn")
        state = await _saved_state("conf-same-turn")
        assert state.booking is None and state.booked_this_call is False
        h.create_booking.assert_not_called()
        # The next turn's "yes" then books, once.
        r, calls = await h.turn("Yes.", "conf-same-turn")
    assert calls == 1
    assert r["response"] == _confirmed("tomorrow")
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_non_affirmation_still_blocked():
    async with _harness() as h:
        _guard(h)
        await _to_recap(h, "conf-no")
        r, calls = await h.turn("No, change the time.", "conf-no")

    assert calls == 2
    assert r["response"] == MODEL_OTHER
    h.create_booking.assert_not_called()


@pytest.mark.asyncio
async def test_chat_channel_unchanged():
    async with _harness() as h:
        _guard(h)
        await h.seed("conf-chat")
        await h.turn("Tomorrow.", "conf-chat", channel="text")
        await h.turn("The second one.", "conf-chat", channel="text")
        r, calls = await h.turn("Yes.", "conf-chat", channel="text")
        state = await _saved_state("conf-chat")

    assert calls == 2
    assert r["response"] == MODEL_BOOKED  # chat: no anything-else question added
    last_tool = [m for m in state.messages if isinstance(m, ToolMessage)][-1]
    assert last_tool.artifact is None


@pytest.mark.asyncio
async def test_log_line_has_no_personal_data(caplog):
    caplog.set_level(logging.INFO, logger="app.agents.graph")
    async with _harness() as h:
        _guard(h)
        await _to_recap(h, "conf-log")
        caplog.clear()
        await h.turn("Yes.", "conf-log")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert lines == ["fixed reply, model call skipped, reason=booking_confirmed"]
    assert "Priya" not in lines[0] and "Vedant" not in lines[0]
    assert not any(ch.isdigit() for ch in lines[0])
