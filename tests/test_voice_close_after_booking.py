"""
Voice: after a booking confirmed on this call, a bare closing reply ends the call
with the fixed goodbye until a new booking flow starts, even if a non-closing
message ("Hello?") came in between.

Real call: booked -> "Hello?" (model re-asked "anything else?") -> "No." used to
go to the model, which said goodbye but end_call stayed False.

Reuses the booking-recap harness: real graph, tools and BookingAgent.chat; only
the model, doctor loader, providers fetch, backends and HTTP lookups are faked.
"""
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.agents.graph import VOICE_GOODBYE_TEXT
from app.utils.consent import mentions_booking
from tests.test_voice_fixed_booking_recap import _harness, _saved_state, _to_recap

MODEL_HELLO = "MODEL: Hello! Is there anything else I can help you with?"
MODEL_NO = "MODEL: Okay, thank you for calling. Goodbye!"


def _with_small_talk(h):
    """Model answers "Hello?" and a bare "no" in text; everything else as the harness."""
    original = h.llm.ainvoke_with_tools

    async def ainvoke_with_tools(messages, operation="chat_with_tools"):
        last = messages[-1]
        if isinstance(last, HumanMessage):
            text = last.content.lower().strip(" .!?")
            if text == "hello":
                h.llm.calls += 1
                return AIMessage(content=MODEL_HELLO)
            if text == "no":
                h.llm.calls += 1
                return AIMessage(content=MODEL_NO)
        return await original(messages, operation)

    h.llm.ainvoke_with_tools = ainvoke_with_tools


async def _book(h, session):
    await _to_recap(h, session)
    r, _ = await h.turn("Yes.", session)
    assert r["booking"]["appointment_id"] == 42
    return r


@pytest.mark.asyncio
async def test_booked_then_hello_then_no_ends_call():
    async with _harness() as h:
        _with_small_talk(h)
        await _book(h, "close-hello")

        hello, hello_calls = await h.turn("Hello?", "close-hello")
        assert hello_calls == 1 and hello["end_call"] is False
        state = await _saved_state("close-hello")
        assert state.awaiting_anything_else is False  # cleared by "Hello?", as before
        assert state.booked_this_call is True and state.new_booking_started is False

        bye, bye_calls = await h.turn("No.", "close-hello")

    assert bye["end_call"] is True
    assert bye["response"] == VOICE_GOODBYE_TEXT
    assert bye_calls == 0  # fixed goodbye: the model is not called
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("closing", ["Nope.", "Nothing.", "That's all.", "No thanks.", "Goodbye."])
async def test_other_closings_after_small_talk_end_call(closing):
    async with _harness() as h:
        _with_small_talk(h)
        await _book(h, "close-words")
        await h.turn("Hello?", "close-words")
        r, calls = await h.turn(closing, "close-words")

    assert r["end_call"] is True and r["response"] == VOICE_GOODBYE_TEXT and calls == 0


@pytest.mark.asyncio
async def test_no_at_recap_before_booking_is_a_decline():
    async with _harness() as h:
        _with_small_talk(h)
        await _to_recap(h, "close-recap")
        r, calls = await h.turn("No.", "close-recap")
        state = await _saved_state("close-recap")

    assert r["end_call"] is False
    assert r["response"] != VOICE_GOODBYE_TEXT
    assert r["booking"] is None
    assert calls == 1  # the model handles the decline
    h.create_booking.assert_not_awaited()
    assert state.booked_this_call is False


@pytest.mark.asyncio
async def test_no_mid_new_booking_slot_offer_does_not_end_call():
    """Availability checked again after the booking (no booking words): the tool marks it."""
    async with _harness() as h:
        _with_small_talk(h)
        await _book(h, "close-new-offer")
        await h.turn("Hello?", "close-new-offer")
        offer, _ = await h.turn("Tomorrow.", "close-new-offer")  # check_availability
        assert offer["end_call"] is False
        assert (await _saved_state("close-new-offer")).new_booking_started is True

        r, calls = await h.turn("No.", "close-new-offer")

    assert r["end_call"] is False
    assert r["response"] != VOICE_GOODBYE_TEXT
    assert calls == 1


@pytest.mark.asyncio
async def test_no_at_second_booking_recap_does_not_end_call():
    async with _harness() as h:
        _with_small_talk(h)
        await _book(h, "close-new-recap")
        await h.turn("Book another appointment for tomorrow.", "close-new-recap")
        await h.turn("The second one.", "close-new-recap")  # propose_booking -> recap
        r, calls = await h.turn("No.", "close-new-recap")

    assert r["end_call"] is False
    assert r["response"] != VOICE_GOODBYE_TEXT
    assert calls == 1
    h.create_booking.assert_awaited_once()


@pytest.mark.asyncio
async def test_second_booking_confirmed_reopens_the_close():
    async with _harness() as h:
        _with_small_talk(h)
        await _book(h, "close-second")
        await h.turn("Book another appointment for tomorrow.", "close-second")
        await h.turn("The second one.", "close-second")
        second, _ = await h.turn("Yes.", "close-second")
        assert second["booking"] is not None
        assert (await _saved_state("close-second")).new_booking_started is False
        await h.turn("Hello?", "close-second")
        r, calls = await h.turn("No.", "close-second")

    assert r["end_call"] is True and r["response"] == VOICE_GOODBYE_TEXT and calls == 0


@pytest.mark.asyncio
async def test_text_channel_never_ends_call():
    async with _harness() as h:
        _with_small_talk(h)
        await h.seed("close-text")
        await h.turn("Tomorrow.", "close-text", channel="text")
        await h.turn("The second one.", "close-text", channel="text")
        await h.turn("Yes.", "close-text", channel="text")
        await h.turn("Hello?", "close-text", channel="text")
        r, _ = await h.turn("No.", "close-text", channel="text")

    assert "end_call" not in r
    assert r["response"] != VOICE_GOODBYE_TEXT


@pytest.mark.parametrize("text", [
    "Book another appointment", "I need an appointment", "Which doctor is free?",
    "Can I get a slot tomorrow?", "Dr. Shah please", "book one more",
])
def test_mentions_booking_true(text):
    assert mentions_booking(text) is True


@pytest.mark.parametrize("text", ["", "Hello?", "No.", "Thanks, goodbye", "What time is it?", "Tomorrow."])
def test_mentions_booking_false(text):
    assert mentions_booking(text) is False
