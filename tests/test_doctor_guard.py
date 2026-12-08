"""Doctor-name guard tests (no real LLM calls)."""
import logging
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.agents.graph import _validate_and_fix_response, create_booking_graph
from app.agents.state import BookingConversationState
from app.services.doctor_cache import DoctorInfo, get_doctor_cache

DOCTORS = [
    DoctorInfo(
        id=1,
        name="Dr. Sneha Shinde",
        specialization="Physiotherapy",
        service_id=1,
        service_name="Physiotherapy Session",
    ),
    DoctorInfo(
        id=2,
        name="Dr. Rahul Patil",
        specialization="Dentist",
        service_id=2,
        service_name="Dental Consultation",
    ),
    DoctorInfo(
        id=3,
        name="Dr. Atharva Jadhav",
        specialization="Skin Specialist",
        service_id=3,
        service_name="Skin Consultation",
    ),
]

REAL_DOCTORS_REPLY = (
    "1. Dr. Sneha Shinde \u2013 Physiotherapy "
    "2. Dr. Rahul Patil \u2013 Dentist "
    "3. Dr. Atharva Jadhav \u2013 Skin Specialist"
)

EXPECTED_TEXT_FALLBACK = (
    "Our doctors are Dr. Sneha Shinde (Physiotherapy), "
    "Dr. Rahul Patil (Dentist), Dr. Atharva Jadhav (Skin Specialist). "
    "Who would you like to see?"
)

EXPECTED_VOICE_FALLBACK = (
    "We have Dr. Sneha Shinde for Physiotherapy, "
    "Dr. Rahul Patil for Dentist, and Dr. Atharva Jadhav for Skin Specialist. "
    "Who would you like to see?"
)


def _state(channel: str = "text", last_user_message: str = "") -> BookingConversationState:
    return BookingConversationState(
        channel=channel,
        last_user_message=last_user_message,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["text", "voice"])
async def test_real_doctors_reply_passes_unchanged(channel):
    """A reply listing all three real doctors is never modified."""
    with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=DOCTORS)):
        result = await _validate_and_fix_response(
            AIMessage(content=REAL_DOCTORS_REPLY),
            _state(channel),
        )

    assert result.content == REAL_DOCTORS_REPLY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [
        "Dr Rahul Patil can see you.",
        "Dr. Patil can see you.",
        "Atharva can see you.",
        "**Dr. Sneha Shinde** can see you.",
    ],
)
async def test_real_doctor_variants_pass_unchanged(reply):
    """Full name, last name, first name and markdown variants all pass."""
    with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=DOCTORS)):
        result = await _validate_and_fix_response(
            AIMessage(content=reply),
            _state("text"),
        )

    assert result.content == reply


@pytest.mark.asyncio
async def test_invented_doctor_replaced_with_text_fallback():
    """An invented doctor is replaced by the real names on text."""
    with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=DOCTORS)):
        result = await _validate_and_fix_response(
            AIMessage(content="I recommend Dr. Anjali Mehta."),
            _state("text"),
        )

    assert result.content == EXPECTED_TEXT_FALLBACK
    assert "Anjali Mehta" not in result.content


@pytest.mark.asyncio
async def test_invented_doctor_replaced_with_voice_fallback():
    """An invented doctor is replaced by one flowing voice sentence."""
    with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=DOCTORS)):
        result = await _validate_and_fix_response(
            AIMessage(content="I recommend Dr. Anjali Mehta."),
            _state("voice"),
        )

    assert result.content == EXPECTED_VOICE_FALLBACK


@pytest.mark.asyncio
async def test_empty_doctor_list_fails_open(caplog):
    """An empty list leaves the reply unchanged and logs an ERROR."""
    reply = "I recommend Dr. Anjali Mehta."

    with (
        caplog.at_level(logging.ERROR),
        patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=[])),
    ):
        result = await _validate_and_fix_response(
            AIMessage(content=reply),
            _state("text"),
        )

    assert result.content == reply
    assert any(
        "doctor guard skipped: no doctors loaded" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.asyncio
async def test_doctor_from_user_message_is_left_alone():
    """A name the user mentioned is not treated as invented."""
    reply = "Dr. Mehta is not available, but Dr. Sneha Shinde is."

    with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=DOCTORS)):
        result = await _validate_and_fix_response(
            AIMessage(content=reply),
            _state("text", last_user_message="I don't have a Dr. Mehta"),
        )

    assert result.content == reply


async def _seed_doctors(session_maker) -> None:
    from app.models.provider import Provider
    from app.models.service import Service

    async with session_maker() as session:
        providers = [
            Provider(
                name="Dr. Sneha Shinde",
                specialization="Physiotherapy",
                email="sneha@test.com",
                is_active=True,
            ),
            Provider(
                name="Dr. Rahul Patil",
                specialization="Dentist",
                email="rahul@test.com",
                is_active=True,
            ),
            Provider(
                name="Dr. Atharva Jadhav",
                specialization="Skin Specialist",
                email="atharva@test.com",
                is_active=True,
            ),
        ]
        session.add_all(providers)
        await session.flush()

        session.add_all(
            [
                Service(
                    provider_id=providers[0].id,
                    name="Physiotherapy Session",
                    duration_minutes=30,
                    price=500,
                ),
                Service(
                    provider_id=providers[1].id,
                    name="Dental Consultation",
                    duration_minutes=30,
                    price=500,
                ),
                Service(
                    provider_id=providers[2].id,
                    name="Skin Consultation",
                    duration_minutes=30,
                    price=500,
                ),
            ]
        )
        await session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["text", "voice"])
async def test_full_chat_turn_with_cold_cache_keeps_real_doctors(
    channel,
    test_session_maker,
    mock_llm_client,
    caplog,
):
    """Regression: a cold cache must not flag the three real doctors.

    The cache is cleared by the autouse reset_doctor_cache fixture. One full
    graph turn loads doctors from the test DB, builds the prompt block and runs
    the guard exactly as production does.
    """
    from app.services.doctor_cache import DoctorCache

    # The autouse fixture has reset the singleton; prove it is cold.
    assert DoctorCache._instance is None or DoctorCache._instance._cache is None

    await _seed_doctors(test_session_maker)

    mock_llm_client.ainvoke_with_tools.return_value = AIMessage(
        content=REAL_DOCTORS_REPLY,
        tool_calls=[],
    )

    graph = create_booking_graph(MemorySaver())
    state = BookingConversationState(channel=channel, last_user_message="5656565656")
    state.messages = [
        HumanMessage(content="Amit"),
        HumanMessage(content="5656565656"),
    ]

    @asynccontextmanager
    async def test_db_session():
        async with test_session_maker() as session:
            yield session

    with (
        caplog.at_level(logging.WARNING),
        patch("app.services.doctor_cache.get_db_session", test_db_session),
    ):
        result = await graph.ainvoke(
            state,
            config={"configurable": {"thread_id": f"cold-cache-{channel}"}},
        )

    final_state = BookingConversationState(**result)
    ai_messages = [m for m in final_state.messages if isinstance(m, AIMessage)]
    assert ai_messages[-1].content == REAL_DOCTORS_REPLY

    assert not any(
        "Invented doctor name" in record.getMessage()
        for record in caplog.records
    )

    cache = await get_doctor_cache()
    assert cache._cache is not None
    assert len(cache._cache) == 3
