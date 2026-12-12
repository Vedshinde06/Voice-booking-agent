"""Doctor-choice resolution in code (no live model, no database)."""
import logging
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.agents.graph import _chat_node_llm
from app.agents.state import BookingConversationState
from app.services.doctor_cache import DoctorCache, DoctorInfo
from app.services.provider_resolver import (
    SPECIALTY_SYNONYMS,
    ordered_providers,
    resolve_provider,
)

# Same doctors as production, deliberately given out of id order.
DOCTORS = [
    DoctorInfo(id=3, name="Dr. Maya Singh", specialization="Skin Specialist",
               service_id=3, service_name="Skin Consultation"),
    DoctorInfo(id=1, name="Dr. Priya Shah", specialization="Physiotherapy",
               service_id=1, service_name="Physiotherapy Session"),
    DoctorInfo(id=2, name="Dr. Ravi Kumar", specialization="Dentist",
               service_id=2, service_name="Dental Consultation"),
]
ORDERED = ordered_providers(DOCTORS)


def _id(text, providers=ORDERED):
    p = resolve_provider(text, providers)
    return None if p is None else (p["id"] if isinstance(p, dict) else p.id)


def test_ordered_list_is_by_id():
    assert [d.id for d in ORDERED] == [1, 2, 3]


# --- a. name -----------------------------------------------------------------

@pytest.mark.parametrize(
    "text,expected",
    [
        ("Priya", 1),
        ("priya please", 1),
        ("Dr. Ravi Kumar", 2),
        ("Ravi Kumar", 2),
        ("dr maya", 3),
        ("Singh", 3),
        ("I'd like Doctor Shah", 1),
    ],
)
def test_name(text, expected):
    assert _id(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Maya Sing", 3),
        ("Priyaa", 1),
        ("Ravi Kumaar", 2),
        ("dr. kumr", 2),
    ],
)
def test_fuzzy_name(text, expected):
    assert _id(text) == expected


# --- b. specialty and synonyms -----------------------------------------------

@pytest.mark.parametrize(
    "key,expected",
    [("skin", 3), ("dental", 2), ("physiotherapy", 1)],
)
def test_every_specialty_synonym(key, expected):
    for phrase in SPECIALTY_SYNONYMS[key]:
        assert _id(f"I need the {phrase}") == expected, phrase


@pytest.mark.parametrize(
    "text,expected",
    [
        ("skin doctor", 3),
        ("Skin care please", 3),
        ("my tooth hurts", 2),
        ("something for my bones", 1),
        ("physio", 1),
    ],
)
def test_plain_word_specialty(text, expected):
    assert _id(text) == expected


# --- c. ordinal --------------------------------------------------------------

@pytest.mark.parametrize(
    "text,expected",
    [
        ("the first one", 1),
        ("first doctor", 1),
        ("the second one", 2),
        ("third", 3),
        ("number 2", 2),
        ("number two", 2),
        ("option 3", 3),
        ("2", 2),
        ("the last one", 3),
    ],
)
def test_ordinal(text, expected):
    assert _id(text) == expected


def test_ordinal_out_of_range_is_none():
    assert _id("the fifth one") is None


# --- None, never a guess -----------------------------------------------------

@pytest.mark.parametrize(
    "text",
    [
        "skin or teeth, not sure",           # two specialties
        "Priya or Ravi",                     # two names
        "the first or the second",           # two ordinals
    ],
)
def test_ambiguous_is_none(text):
    assert _id(text) is None


@pytest.mark.parametrize(
    "text",
    ["Dr. Neha", "Dr. Sharma please", "", "yes", "okay", "may I see someone"],
)
def test_unknown_is_none(text):
    assert _id(text) is None


def test_same_surname_is_ambiguous():
    providers = ordered_providers(
        [
            {"id": 1, "name": "Dr. Asha Rao", "specialization": "Dentist", "service_id": 1},
            {"id": 2, "name": "Dr. Kiran Rao", "specialization": "Skin", "service_id": 2},
        ]
    )
    assert _id("Dr. Rao", providers) is None
    assert _id("Kiran Rao", providers) == 2


# --- ordinals with id gaps and inactive providers ----------------------------

def test_ordinals_ignore_id_gaps_and_inactive():
    raw = [
        {"id": 9, "name": "Dr. Maya Singh", "specialization": "Skin Specialist", "service_id": 30},
        {"id": 2, "name": "Dr. Priya Shah", "specialization": "Physiotherapy", "service_id": 10},
        {"id": 4, "name": "Dr. Old Doctor", "specialization": "Dentist", "service_id": 40,
         "is_active": False},
        {"id": 5, "name": "Dr. Ravi Kumar", "specialization": "Dentist", "service_id": 20},
        {"id": 7, "name": "Dr. No Service", "specialization": "Dentist", "service_id": None},
    ]
    providers = ordered_providers(raw)
    assert [p["id"] for p in providers] == [2, 5, 9]

    assert _id("the first one", providers) == 2
    assert _id("second", providers) == 5
    assert _id("number 3", providers) == 9
    assert _id("the last one", providers) == 9
    assert _id("number 4", providers) is None
    # The inactive doctor is never resolved, by name or by position.
    assert _id("Dr. Old Doctor", providers) is None


def test_prompt_block_numbers_by_position_not_id():
    raw = [
        DoctorInfo(id=9, name="Dr. Maya Singh", specialization="Skin Specialist",
                   service_id=30, service_name="Skin Consultation"),
        DoctorInfo(id=2, name="Dr. Priya Shah", specialization="Physiotherapy",
                   service_id=10, service_name="Physiotherapy Session"),
    ]
    block = DoctorCache().get_system_prompt_block(raw)
    assert "  1. Dr. Priya Shah, Physiotherapy, service: Physiotherapy Session, provider_id=2" in block
    assert "  2. Dr. Maya Singh, Skin Specialist, service: Skin Consultation, provider_id=9" in block
    # The spoken fallback uses the same order.
    fallback = DoctorCache().get_fallback_text("voice", raw)
    assert fallback.index("Priya") < fallback.index("Maya")


# --- real transcript inputs --------------------------------------------------

@pytest.mark.parametrize(
    "text,expected",
    [
        ("I want to see Neha's name", None),
        ("I would like to connect with doctor at first skin care", 3),  # Skin
        ("Yeah. A first doctor.", 1),  # first in the list
    ],
)
def test_real_transcript_inputs(text, expected):
    assert _id(text) == expected


# --- wiring into the graph ---------------------------------------------------

def _choice_state(message: str, **kwargs) -> BookingConversationState:
    return BookingConversationState(
        user_id=7,
        last_user_message=message,
        messages=[HumanMessage(content=message)],
        **kwargs,
    )


def _system_prompt(mock_llm_client) -> str:
    messages = mock_llm_client.ainvoke_with_tools.call_args.args[0]
    assert isinstance(messages[0], SystemMessage)
    return messages[0].content


async def _run(state):
    with patch("app.agents.graph.get_doctors", new=AsyncMock(return_value=DOCTORS)):
        return await _chat_node_llm(state)


CHOICE_LINE = "The user chose provider_id=3 (Dr. Maya Singh, Skin Specialist)."


async def test_resolved_choice_adds_prompt_line(mock_llm_client):
    command = await _run(_choice_state("skin doctor please"))
    assert CHOICE_LINE in _system_prompt(mock_llm_client)
    assert command.update["resolved_provider_id"] == 3


async def test_unresolved_choice_adds_nothing(mock_llm_client):
    command = await _run(_choice_state("I want to see Neha's name"))
    assert "The user chose" not in _system_prompt(mock_llm_client)
    assert command.update["resolved_provider_id"] is None


async def test_not_at_choice_step_adds_nothing(mock_llm_client):
    # Not registered yet.
    state = _choice_state("skin doctor please")
    state.user_id = None
    await _run(state)
    assert "The user chose" not in _system_prompt(mock_llm_client)

    # Doctor already chosen.
    mock_llm_client.ainvoke_with_tools.reset_mock()
    state = _choice_state("skin doctor please", provider_id=1)
    await _run(state)
    assert "The user chose" not in _system_prompt(mock_llm_client)


async def test_wrong_check_availability_id_is_corrected(mock_llm_client, caplog):
    mock_llm_client.ainvoke_with_tools.return_value = AIMessage(
        content="",
        tool_calls=[{
            "name": "check_availability",
            "args": {"provider_id": 1, "date_text": "tomorrow"},
            "id": "call_1",
        }],
    )
    with caplog.at_level(logging.WARNING):
        command = await _run(_choice_state("Maya Sing tomorrow"))

    call = command.update["messages"][0].tool_calls[0]
    assert call["args"] == {"provider_id": 3, "date_text": "tomorrow"}
    assert any(
        "check_availability provider_id corrected: model=1 resolved=3" in r.getMessage()
        for r in caplog.records
    )


async def test_matching_check_availability_id_is_untouched(mock_llm_client, caplog):
    response = AIMessage(
        content="",
        tool_calls=[{
            "name": "check_availability",
            "args": {"provider_id": 3, "date_text": "tomorrow"},
            "id": "call_1",
        }],
    )
    mock_llm_client.ainvoke_with_tools.return_value = response
    with caplog.at_level(logging.WARNING):
        command = await _run(_choice_state("skin, tomorrow"))

    assert command.update["messages"][0].tool_calls == response.tool_calls
    assert not any("corrected" in r.getMessage() for r in caplog.records)


async def test_resolution_holds_for_the_rest_of_the_turn(mock_llm_client):
    """A later LLM step in the same turn reuses the turn's resolution."""
    state = _choice_state("skin doctor please", resolved_provider_id=3)
    # An earlier step this turn already ran a tool (provider_id now set).
    state.provider_id = 2
    state.messages = [
        HumanMessage(content="skin doctor please"),
        AIMessage(content="", tool_calls=[{
            "name": "list_providers", "args": {}, "id": "call_0",
        }]),
        ToolMessage(content="Providers: ...", tool_call_id="call_0"),
    ]
    mock_llm_client.ainvoke_with_tools.return_value = AIMessage(
        content="",
        tool_calls=[{
            "name": "check_availability",
            "args": {"provider_id": 2, "date_text": "today"},
            "id": "call_1",
        }],
    )
    command = await _run(state)
    assert CHOICE_LINE in _system_prompt(mock_llm_client)
    assert command.update["messages"][0].tool_calls[0]["args"]["provider_id"] == 3


async def test_next_turn_starts_fresh(mock_llm_client):
    """A stale resolution from an earlier turn is not reused."""
    state = _choice_state("hmm, not sure", resolved_provider_id=3)
    command = await _run(state)
    assert "The user chose" not in _system_prompt(mock_llm_client)
    assert command.update["resolved_provider_id"] is None
