"""
After a booking in this call/chat, change / move / reschedule / cancel requests
get a fixed, honest reply (no model call, no new booking):

  "I can't change or cancel an existing booking on this call. Please contact
   the clinic directly to change or cancel it. Would you like to book another
   appointment?"

Reuses the booking-recap harness: fake model, faked backends, no DB.
"""
import logging

import pytest
from langchain_core.messages import AIMessage

from app.agents.graph import NO_MODIFY_TEXT, VOICE_GOODBYE_TEXT
from app.agents.state import BookingConversationState
from app.prompts.booking import build_system_prompt
from app.utils.consent import is_modify_request
from tests.test_voice_fixed_booking_recap import MODEL_OTHER, _harness, _saved_state, _to_recap

TRIGGERS = [
    "No. Change the time.",
    "Cancel my appointment.",
    "Reschedule it.",
    "Can I move it to 3 PM?",
    "I need a different time.",
    "Could we switch it to another day?",
    "Please modify my booking.",
    "I want to cancel.",
]
NOT_TRIGGERS = [
    "Book another appointment with the dentist.",
    "Book me another one with the dentist.",
    "Can I book another appointment at a different time?",
    "I'd like a second appointment.",
    "No thanks, goodbye.",
    "Yes.",
    "What time is it booked for?",
    "Thank you.",
]


async def _book(h, session, channel="voice"):
    if channel == "voice":
        await _to_recap(h, session)
    else:
        await h.seed(session)
        await h.turn("Tomorrow.", session, channel="text")
        await h.turn("The second one.", session, channel="text")
    r, _ = await h.turn("Yes.", session, channel=channel)
    assert r["booking"]["appointment_id"] == 42
    return r


@pytest.mark.asyncio
async def test_exact_failing_call_change_the_time():
    async with _harness() as h:
        await _book(h, "nomod-real")
        r, calls = await h.turn("No. Change the time.", "nomod-real")
        state = await _saved_state("nomod-real")

    assert calls == 0
    assert r["response"] == NO_MODIFY_TEXT
    assert r["booking"] is None and r["end_call"] is False
    h.create_booking.assert_awaited_once()  # no new booking
    assert state.awaiting_anything_else is True
    assert isinstance(state.messages[-1], AIMessage) and state.messages[-1].content == NO_MODIFY_TEXT


@pytest.mark.asyncio
@pytest.mark.parametrize("message", TRIGGERS)
async def test_change_and_cancel_wordings_trigger(message):
    async with _harness() as h:
        await _book(h, "nomod-words")
        r, calls = await h.turn(message, "nomod-words")

    assert calls == 0
    assert r["response"] == NO_MODIFY_TEXT
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message", ["Book another appointment with the dentist.", "Book me another one with the dentist."]
)
async def test_booking_another_goes_to_model(message):
    async with _harness() as h:
        await _book(h, "nomod-another")
        r, calls = await h.turn(message, "nomod-another")

    assert calls >= 1
    assert r["response"] != NO_MODIFY_TEXT


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["Cancel my appointment.", "No, change the time."])
async def test_before_any_booking_these_words_go_to_model(message):
    async with _harness() as h:
        await _to_recap(h, "nomod-before")  # proposal stored, nothing booked yet
        r, calls = await h.turn(message, "nomod-before")
        state = await _saved_state("nomod-before")

    assert calls == 2
    assert r["response"] == MODEL_OTHER
    assert state.booked_this_call is False
    h.create_booking.assert_not_called()


@pytest.mark.asyncio
async def test_no_thanks_goodbye_after_fixed_reply_ends_voice_call():
    async with _harness() as h:
        await _book(h, "nomod-bye")
        await h.turn("Cancel my appointment.", "nomod-bye")
        r, calls = await h.turn("No thanks, goodbye.", "nomod-bye")

    assert calls == 0
    assert r["response"] == VOICE_GOODBYE_TEXT
    assert r["end_call"] is True


@pytest.mark.asyncio
async def test_yes_after_fixed_reply_goes_to_model_not_restate():
    """'Yes' answers 'book another appointment?': the model starts a new booking."""
    async with _harness() as h:
        await _book(h, "nomod-yes")
        await h.turn("Change the time.", "nomod-yes")
        r, calls = await h.turn("Yes.", "nomod-yes")

    assert calls >= 1
    assert not r["response"].startswith("Your appointment with")


@pytest.mark.asyncio
async def test_chat_gets_fixed_reply_without_end_call():
    async with _harness() as h:
        await _book(h, "nomod-chat", channel="text")
        r, calls = await h.turn("Cancel my appointment.", "nomod-chat", channel="text")
        state = await _saved_state("nomod-chat")
        assert calls == 0
        assert r["response"] == NO_MODIFY_TEXT
        assert "end_call" not in r
        assert state.booked_this_call is True
        assert state.awaiting_anything_else is False  # voice-only flag untouched

        r2, calls2 = await h.turn("No thanks, goodbye.", "nomod-chat", channel="text")
    assert calls2 >= 1  # chat: the model answers, as today
    assert "end_call" not in r2
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_flag_persists_across_turns():
    async with _harness() as h:
        await _book(h, "nomod-persist")
        await h.turn("What is the address?", "nomod-persist")
        await h.turn("Okay.", "nomod-persist")
        state = await _saved_state("nomod-persist")
        assert state.booked_this_call is True and state.booking is None
        r, calls = await h.turn("Actually, cancel it.", "nomod-persist")
    assert calls == 0
    assert r["response"] == NO_MODIFY_TEXT


@pytest.mark.parametrize("channel", ["voice", "text"])
def test_prompt_has_no_modify_instruction(channel):
    prompt = build_system_prompt(BookingConversationState(), channel)
    assert "change doctor or date at any point" not in prompt
    assert "call the tool again" not in prompt.split("Before a booking is confirmed")[0]
    assert "After a booking is made you CANNOT change, move, reschedule or cancel it" in prompt
    assert "Never say a booking was cancelled, changed, moved or rescheduled" in prompt
    assert "Only book an additional appointment if the caller explicitly asks" in prompt


def test_tool_comment_no_longer_invites_modifying():
    import pathlib

    import app.tools.booking_tools as tools

    source = pathlib.Path(tools.__file__).read_text(encoding="utf-8")
    assert "so user can modify time" not in source


@pytest.mark.asyncio
async def test_log_line_has_no_personal_data(caplog):
    caplog.set_level(logging.INFO, logger="app.agents.graph")
    async with _harness() as h:
        await _book(h, "nomod-log")
        caplog.clear()
        await h.turn("Cancel my appointment with Dr. Priya Shah at 10:30.", "nomod-log")

    lines = [r.getMessage() for r in caplog.records if "fixed reply" in r.getMessage()]
    assert lines == ["fixed reply, model call skipped, reason=no_modify"]
    assert "Priya" not in lines[0] and "Vedant" not in lines[0]
    assert not any(ch.isdigit() for ch in lines[0])


@pytest.mark.parametrize("text", TRIGGERS + ["reschedule", "Postpone it please", "push it back"])
def test_is_modify_request_true(text):
    assert is_modify_request(text)


@pytest.mark.parametrize("text", NOT_TRIGGERS + ["", "   "])
def test_is_modify_request_false(text):
    assert not is_modify_request(text)
