"""
Voice: restate a booking the caller may never have heard.

Real call: the caller said "Yes." to confirm, then "Yes." again ~1.7 s later.
The worker dropped turn 1's reply (the confirmation + "anything else?"), so the
second "Yes." answered a question the caller never heard. Now a plain yes while
awaiting_anything_else is set, with a booking made in this call, gets a fixed
restatement (no model call) and the flag stays set so "no thanks" still ends
the call. Reuses the booking-recap harness: fake model, faked backends, no DB.
"""
import logging
from datetime import timedelta

import pytest

from app.agents.graph import VOICE_GOODBYE_TEXT, _booking_restate_text
from app.utils.consent import is_bare_affirmation
from tests.test_voice_fixed_booking_recap import (
    MODEL_OTHER,
    _harness,
    _saved_state,
    _to_recap,
    _today,
)


def _restate(day_words: str, time_words: str = "10:30 AM") -> str:
    return (
        f"Your appointment with Dr. Priya Shah for {day_words} at {time_words} is booked "
        "and pending the doctor's approval. What else can I help you with?"
    )


async def _book(h, session, date_message="Tomorrow."):
    """Slot offer, slot pick (recap), then 'Yes.' books. Returns the booking turn."""
    await _to_recap(h, session, date_message=date_message)
    return await h.turn("Yes.", session)


@pytest.mark.asyncio
async def test_real_call_scenario_dropped_confirmation():
    async with _harness() as h:
        session = "restate-real"
        # Turn 1: "Yes." books. Its reply is never delivered to the caller.
        r1, calls1 = await _book(h, session)
        assert r1["booking"]["appointment_id"] == 42
        assert calls1 == 1  # updated: the confirmation is now a fixed reply
        state = await _saved_state(session)
        assert state.awaiting_anything_else is True

        # Turn 2: "Yes." again -> restated, no model call.
        r2, calls2 = await h.turn("Yes.", session)
        assert calls2 == 0
        assert r2["response"] == _restate("tomorrow")
        assert r2["end_call"] is False
        assert r2["booking"] is None
        state = await _saved_state(session)
        assert state.awaiting_anything_else is True
        assert state.messages[-1].content == _restate("tomorrow")  # normal AI message

        # Turn 3: "No thanks, goodbye" -> existing end_call path.
        r3, calls3 = await h.turn("No thanks, goodbye.", session)
        assert calls3 == 0
        assert r3["response"] == VOICE_GOODBYE_TEXT
        assert r3["end_call"] is True

    h.create_booking.assert_awaited_once()  # the restate never books again


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["Yes.", "yeah", "Yep!", "Yes please.", "yup"])
async def test_plain_affirmations_restate(message):
    async with _harness() as h:
        await _book(h, "restate-words")
        r, calls = await h.turn(message, "restate-words")

    assert calls == 0
    assert r["response"] == _restate("tomorrow")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message", ["Yes, book another one.", "Okay.", "Sure."]
)
async def test_anything_more_than_plain_yes_goes_to_model(message):
    async with _harness() as h:
        await _book(h, "restate-more")
        r, calls = await h.turn(message, "restate-more")
        state = await _saved_state("restate-more")

    assert calls >= 1
    assert r["response"] != _restate("tomorrow")
    assert state.awaiting_anything_else is False  # cleared as today


@pytest.mark.asyncio
async def test_yes_with_change_wording_gets_no_modify_reply():
    """Changed with the no-modify rule: after a booking, change wording gets the
    fixed "can't change or cancel" reply (no model call), not the model."""
    from app.agents.graph import NO_MODIFY_TEXT

    async with _harness() as h:
        await _book(h, "restate-change")
        r, calls = await h.turn("Yes, I want to change it.", "restate-change")

    assert calls == 0
    assert r["response"] == NO_MODIFY_TEXT


@pytest.mark.asyncio
async def test_plain_yes_without_booking_in_call_goes_to_model():
    async with _harness() as h:
        await h.seed("restate-none")
        from app.agents import graph as graph_module
        await graph_module.booking_graph.aupdate_state(
            {"configurable": {"thread_id": "restate-none"}},
            {"awaiting_anything_else": True},
            as_node="chat_node",
        )
        r, calls = await h.turn("Yes.", "restate-none")

    assert calls == 2  # unchanged: the model (fake tries confirm, which errors)
    assert r["response"] == MODEL_OTHER


@pytest.mark.asyncio
async def test_summary_survives_later_turns_and_is_replaced_by_newer_booking():
    async with _harness() as h:
        session = "restate-replace"
        await _book(h, session, date_message="Tomorrow.")
        first = (await _saved_state(session)).booking_summary
        assert first == {
            "provider_name": "Dr. Priya Shah",
            "date": (_today() + timedelta(days=1)).isoformat(),
            "start_time": "10:30",
            "status": "pending",
        }

        # Later turns: the per-turn booking clear leaves the summary alone.
        await h.turn("Yes.", session)  # restate
        await h.turn("Today.", session)  # new availability check
        state = await _saved_state(session)
        assert state.booking is None or state.booking == {}  # cleared per turn
        assert state.booking_summary == first

        # A second booking replaces it.
        await h.turn("The second one.", session)
        r, _ = await h.turn("Yes.", session)
        # updated: the confirmation is now a fixed reply, not the model's text
        assert r["response"].startswith("You're booked with Dr. Priya Shah for today at")
        second = (await _saved_state(session)).booking_summary
        assert second["date"] == _today().isoformat()

        r, calls = await h.turn("Yes.", session)
        assert calls == 0
        assert r["response"] == _restate("today")


@pytest.mark.asyncio
async def test_chat_channel_unchanged():
    async with _harness() as h:
        session = "restate-chat"
        await h.seed(session)
        await h.turn("Tomorrow.", session, channel="text")
        await h.turn("The second one.", session, channel="text")
        r1, _ = await h.turn("Yes.", session, channel="text")
        assert r1["booking"]["appointment_id"] == 42
        state = await _saved_state(session)
        assert state.booking_summary is None
        assert state.awaiting_anything_else is False

        r2, calls = await h.turn("Yes.", session, channel="text")
    assert calls == 2  # the model, as today
    assert r2["response"] == MODEL_OTHER


@pytest.mark.asyncio
async def test_log_line_has_no_personal_data(caplog):
    caplog.set_level(logging.INFO, logger="app.agents.graph")
    async with _harness() as h:
        await _book(h, "restate-log")
        caplog.clear()
        await h.turn("Yes.", "restate-log")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert lines == ["fixed reply, model call skipped, reason=booking_restate"]
    for line in lines:
        assert "Priya" not in line and "Vedant" not in line
        assert not any(ch.isdigit() for ch in line)


def test_restate_text_falls_back_when_data_missing():
    today = _today()
    good = {"provider_name": "Dr. Priya Shah", "date": today.isoformat(),
            "start_time": "14:30", "status": "pending"}
    assert _booking_restate_text(good, today) == _restate("today", "2:30 PM")
    later = today + timedelta(days=5)
    assert _booking_restate_text({**good, "date": later.isoformat()}, today) == _restate(
        f"{later.strftime('%A')}, {later.day} {later.strftime('%B')}", "2:30 PM"
    )
    assert _booking_restate_text(None, today) is None
    assert _booking_restate_text({**good, "provider_name": "Unknown"}, today) is None
    assert _booking_restate_text({**good, "date": "bad"}, today) is None
    assert _booking_restate_text({**good, "start_time": None}, today) is None


@pytest.mark.parametrize(
    "text, expected",
    [("Yes.", True), ("yeah", True), ("Yep!", True), ("yes please", True), ("YES", True),
     ("please", False), ("yes, book another one", False), ("yes I want to change it", False),
     ("okay", False), ("sure", False), ("no", False), ("", False)],
)
def test_is_bare_affirmation(text, expected):
    assert is_bare_affirmation(text) is expected
