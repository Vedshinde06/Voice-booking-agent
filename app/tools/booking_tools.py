"""
Booking Tools for LangGraph ToolNode.

These tools wrap the backend booking logic so the LLM can call them.
The LLM supplies only what the user said; all identity and flow data
(user_id, provider_id, service_id, date, slots) live in the graph state
and are written by the tools, never taken from LLM arguments.

Tools return ToolMessage with data/errors only — the LLM is responsible
for generating all user-facing text on the next turn.

Tools:
    register_user(name, phone)
    list_providers()
    check_availability(provider_id, date_text)
    propose_booking(slot_number)
    confirm_booking()
"""
from __future__ import annotations

import re
from datetime import date, datetime, time
from typing import Annotated, Any, List, Optional
from zoneinfo import ZoneInfo

from langchain_core.messages import ToolMessage
from langchain_core.tools import tool, InjectedToolCallId
from langgraph.prebuilt import InjectedState
from langgraph.types import Command

from app.schemas.booking import AvailabilityRequest, BookingRequest, BookingEnriched
from app.tools.availability import check_availability as check_availability_backend
from app.tools.booking import create_booking as create_booking_backend
from app.core.http_client import get_http_client
from app.observability.logging_config import get_logger
from app.services.provider_resolver import ordered_providers
from app.utils.date_parser import parse_date
from app.utils.consent import is_affirmation

logger = get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")

# ToolMessage.artifact keys: a reply the voice graph speaks as-is, without a model call.
FIXED_REPLY_KEY = "fixed_reply"
FIXED_REPLY_REASON_KEY = "fixed_reply_reason"
# Reason with no text: the voice graph builds the reply from the doctor list.
REGISTERED_DOCTOR_LIST_REASON = "registered_doctor_list"
# Reason with no text: the voice graph builds the slot offer from offered_slots.
SLOT_OFFER_REASON = "slot_offer"
# Reason with proposal data: the voice graph builds the booking recap.
BOOKING_RECAP_REASON = "booking_recap"
# Reason with no text: the voice graph speaks the confirmation from booking_summary.
BOOKING_CONFIRMED_REASON = "booking_confirmed"


async def _fetch_providers() -> Optional[List[dict]]:
    """Fetch all active providers with their first service, ordered by id."""
    try:
        async with get_http_client() as client:
            response = await client.get("/providers/?active_only=true")
            if not response.is_success:
                return None
            providers = response.json()
            provider_details = []
            for provider in sorted(providers, key=lambda p: p["id"]):
                svc_response = await client.get(f"/services/?provider_id={provider['id']}")
                service_name = "N/A"
                service_id = None
                if svc_response.is_success:
                    services = svc_response.json()
                    if services:
                        service_name = services[0]["name"]
                        service_id = services[0]["id"]
                provider_details.append({
                    "id": provider["id"],
                    "name": provider["name"],
                    "specialization": provider["specialization"],
                    "service_id": service_id,
                    "service_name": service_name,
                })
            return provider_details
    except Exception:
        return None


def _validate_phone(phone: str) -> Optional[str]:
    """Return error message if phone is invalid, else None."""
    cleaned = phone.replace(" ", "").replace("-", "")
    if not cleaned.isdigit() or len(cleaned) != 10:
        return "ERROR: phone must be exactly 10 digits."
    return None


def _validate_name(name: str) -> Optional[str]:
    """Return error message if name is invalid, else None."""
    stripped = name.strip()
    if len(stripped) < 2:
        return "ERROR: name must be at least 2 letters with no digits."
    if any(c.isdigit() for c in stripped):
        return "ERROR: name must be at least 2 letters with no digits."
    return None


def _normalize_name(name: str) -> str:
    """Normalize name: casefold and collapse spaces."""
    return re.sub(r'\s+', ' ', name.strip().casefold())


def _normalize_phone(phone: str) -> str:
    """Normalize phone: digits only."""
    return re.sub(r'\D', '', phone)


def _format_phone_for_readback(phone: str) -> str:
    """Format phone digits as 3-3-4 for readback."""
    digits = _normalize_phone(phone)
    if len(digits) == 10:
        return f"{digits[:3]} {digits[3:6]} {digits[6:]}"
    return digits


def _readback_sentence(name: str, phone: str) -> str:
    """The exact readback the caller hears (phone grouped 3-3-4)."""
    return (
        f"Let me confirm: your name is {name.strip()} and your phone number is "
        f"{_format_phone_for_readback(phone)}. Is that correct?"
    )


def _readback_instruction(name: str, phone: str) -> str:
    """Tool result asking the model to read the identity back exactly once."""
    sentence = _readback_sentence(name, phone)
    return (
        f'READBACK_REQUIRED: Say exactly: "{sentence}" Then wait for the caller. '
        "If they say yes, call register_user again with the same name and phone. "
        "If something is wrong, change only that part and call register_user again. "
        "Do not continue until the caller says yes."
    )


@tool
async def register_user(
    name: str,
    phone: str,
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[Any, InjectedState],
) -> Command:
    """
    Register a new user or look up existing user by phone.

    Phone: exactly 10 digits after stripping spaces/dashes.
    Name: at least 2 letters, no digits.
    Looks up the user by phone. If it exists, reuses the DB record.
    Otherwise creates it (email null).
    Sets state: user_id, user_name, user_phone.

    Voice channel: two-phase readback, done once by this gate.
    - First call: store pending_identity, return READBACK_REQUIRED.
    - Second call (later turn, same values, affirmation): proceed with registration.
    - Phone already registered in this call: proceed without a readback.
    Text channel: immediate registration.
    """
    # Log without personal data
    logger.info("register_user tool called")

    phone_error = _validate_phone(phone)
    if phone_error:
        return Command(
            update={
                "messages": [ToolMessage(content=phone_error, tool_call_id=tool_call_id)],
            }
        )

    name_error = _validate_name(name)
    if name_error:
        return Command(
            update={"messages": [ToolMessage(content=name_error, tool_call_id=tool_call_id)]}
        )

    cleaned_phone = phone.replace(" ", "").replace("-", "")
    normalized_name = _normalize_name(name)
    normalized_phone = _normalize_phone(phone)

    # Voice channel: the gate (not the model) asks for the single readback.
    # - Already registered with this phone in this call: no readback again.
    # - Pending identity with the same values, confirmed on a later turn: register.
    # - Otherwise: store pending_identity and return READBACK_REQUIRED.
    already_confirmed = False
    confirmed_now = False
    if state.channel == "voice":
        already_confirmed = (
            state.user_id is not None
            and _normalize_phone(state.user_phone or "") == normalized_phone
        )
        pending = state.pending_identity
        confirmed_now = (
            pending is not None
            and pending.get("name") == normalized_name
            and pending.get("phone") == normalized_phone
            and state.turn_count > pending.get("turn", 0)
            and is_affirmation(state.last_user_message)
        )
        if not already_confirmed and not confirmed_now:
            if (
                pending is not None
                and pending.get("name") == normalized_name
                and pending.get("phone") == normalized_phone
            ):
                new_pending = pending  # same values: keep the turn it was first read back
            else:
                new_pending = {
                    "name": normalized_name,
                    "phone": normalized_phone,
                    "turn": state.turn_count,
                }
            return Command(
                update={
                    "messages": [
                        ToolMessage(
                            content=_readback_instruction(name, phone),
                            tool_call_id=tool_call_id,
                            # Not sent to the model: the voice graph speaks this
                            # sentence itself and skips the second model call.
                            artifact={
                                FIXED_REPLY_KEY: _readback_sentence(name, phone),
                                FIXED_REPLY_REASON_KEY: "readback",
                            },
                        )
                    ],
                    "pending_identity": new_pending,
                }
            )

    # Voice, registering right after the caller said yes to the readback: the
    # voice graph speaks the "you're all set" + doctor list reply itself.
    # Not for the already-registered-in-this-call path or the text channel.
    registered_artifact = (
        {FIXED_REPLY_REASON_KEY: REGISTERED_DOCTOR_LIST_REASON}
        if state.channel == "voice" and confirmed_now and not already_confirmed
        else None
    )

    # Text channel, or voice with valid affirmation - proceed with registration
    try:
        async with get_http_client() as client:
            response = await client.get(f"/users/by-phone/{cleaned_phone}")

            if response.is_success:
                user_data = response.json()
                user_id = user_data["id"]
                existing_name = user_data["name"]
                return Command(
                    update={
                        "messages": [
                            ToolMessage(
                                content=f"Welcome back, {existing_name}! You're already registered.",
                                tool_call_id=tool_call_id,
                                artifact=registered_artifact,
                            )
                        ],
                        "user_id": user_id,
                        "user_name": existing_name,
                        "user_phone": cleaned_phone,
                        "pending_identity": None,
                        "phone_digit_buffer": "",
                        "extracted_phone": None,
                    }
                )

            elif response.status_code == 404:
                create_response = await client.post(
                    "/users/",
                    json={"name": name.strip(), "phone": cleaned_phone, "email": None},
                )
                if create_response.is_success:
                    user_data = create_response.json()
                    user_id = user_data["id"]
                    return Command(
                        update={
                            "messages": [
                                ToolMessage(
                                    content=f"Thanks, {name.strip()}! You're now registered.",
                                    tool_call_id=tool_call_id,
                                    artifact=registered_artifact,
                                )
                            ],
                            "user_id": user_id,
                            "user_name": name.strip(),
                            "user_phone": cleaned_phone,
                            "pending_identity": None,
                            "phone_digit_buffer": "",
                            "extracted_phone": None,
                        }
                    )
                else:
                    error_detail = create_response.json().get("detail", "Unknown error")
                    return Command(
                        update={
                            "messages": [
                                ToolMessage(
                                    content=f"ERROR: failed to create user: {error_detail}",
                                    tool_call_id=tool_call_id,
                                )
                            ],
                        }
                    )
            else:
                error_detail = response.json().get("detail", "Unknown error")
                return Command(
                    update={
                        "messages": [
                            ToolMessage(
                                content=f"ERROR: failed to look up user: {error_detail}",
                                tool_call_id=tool_call_id,
                            )
                        ],
                    }
                )

    except Exception as e:
        logger.error("register_user tool error: %s", e)
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: couldn't process your information: {str(e)}",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )


@tool
async def list_providers(
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[Any, InjectedState],
) -> Command:
    """
    List all active providers from the DB, ordered by id.

    Returns: provider id, name, specialization, service id, service name.
    """
    logger.info("list_providers tool called")

    provider_details = await _fetch_providers()
    if provider_details is None:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: couldn't fetch the list of doctors.", tool_call_id=tool_call_id)]}
        )
    # Same order and numbering as the system prompt list and the resolver.
    provider_details = ordered_providers(provider_details)

    if not provider_details:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: no doctors available at the moment.", tool_call_id=tool_call_id)]}
        )

    providers_text = "\n".join(
        f"{i+1}. {p['name']} - {p['specialization']} (service {p['service_id']}: {p['service_name']})"
        for i, p in enumerate(provider_details)
    )

    return Command(
        update={
            "messages": [
                ToolMessage(
                    content=f"Providers:\n{providers_text}",
                    tool_call_id=tool_call_id,
                )
            ],
        }
    )


@tool
async def check_availability(
    provider_id: int,
    date_text: str,
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[Any, InjectedState],
) -> Command:
    """
    Check available time slots for a provider and date.

    Requires user_id in state. Parses date_text with parse_date.
    provider_id must exist; the provider's single service is used automatically.
    Sets state: provider_id, service_id, date, offered_slots. Clears selected_slot.
    """
    # Log without personal data
    logger.info("check_availability tool: provider_id=%d", provider_id)

    if state.user_id is None:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: register the user first.", tool_call_id=tool_call_id)]}
        )

    today_ist = datetime.now(IST).date()
    parsed_date = parse_date(date_text, today_ist)
    if parsed_date is None:
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=(
                            "ERROR: I couldn't understand that date. Try '3 Dec 2026', "
                            "'2026-12-03', 'tomorrow' or 'next Monday'."
                        ),
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    if parsed_date < today_ist:
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: {parsed_date.isoformat()} has already passed. Please pick a future date.",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    provider_details = await _fetch_providers()
    if provider_details is None:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: couldn't fetch the list of doctors.", tool_call_id=tool_call_id)]}
        )

    provider = next((p for p in provider_details if p["id"] == provider_id), None)
    if provider is None:
        valid_ids = ", ".join(str(p["id"]) for p in provider_details)
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: provider {provider_id} not found. Valid provider ids: {valid_ids}.",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    service_id = provider["service_id"]
    if service_id is None:
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: provider {provider_id} has no service configured.",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    try:
        request = AvailabilityRequest(
            provider_id=provider_id,
            service_id=service_id,
            date=parsed_date,
        )
        response = await check_availability_backend(request)

        if not response.slots:
            date_str = parsed_date.isoformat()
            return Command(
                update={
                    "messages": [
                        ToolMessage(
                            content=f"No slots available for {date_str}.",
                            tool_call_id=tool_call_id,
                        )
                    ],
                    "provider_id": provider_id,
                    "service_id": service_id,
                    "date": parsed_date,
                    "offered_slots": [],
                    "selected_slot": None,
                    "new_booking_started": True,
                }
            )

        # Limit to max 3 slots for voice (per prompt rules)
        limited_slots = response.slots[:3]

        slots_text = "\n".join(
            f"{i+1}. {slot.start_time} - {slot.end_time} IST"
            for i, slot in enumerate(limited_slots)
        )

        offered_slots = [
            {"start_time": s.start_time, "end_time": s.end_time}
            for s in limited_slots
        ]

        # Also limit availability in state so LLM sees only 3
        availability = {
            "slots": [
                {"start_time": s.start_time, "end_time": s.end_time}
                for s in limited_slots
            ]
        }

        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=(
                            f"Available slots for {parsed_date} (Asia/Kolkata):\n"
                            f"{slots_text}\n\n"
                            f"Select a slot by number (1-{len(limited_slots)})."
                        ),
                        tool_call_id=tool_call_id,
                        # Voice: the graph may speak the slot offer itself (it
                        # still checks the caller's words before skipping the model).
                        artifact=(
                            {FIXED_REPLY_REASON_KEY: SLOT_OFFER_REASON}
                            if state.channel == "voice"
                            else None
                        ),
                    )
                ],
                "provider_id": provider_id,
                "service_id": service_id,
                "date": parsed_date,
                "offered_slots": offered_slots,
                "availability": availability,
                "selected_slot": None,
                "new_booking_started": True,
            }
        )

    except Exception as e:
        logger.error("Availability check failed: %s", e)
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: couldn't check availability: {str(e)}",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )


@tool
async def propose_booking(
    slot_number: int,
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[Any, InjectedState],
) -> Command:
    """
    Propose a booking for the selected slot number.

    Requires offered_slots in state. The number must be within range.
    Sets state: selected_slot, proposed_at_turn. Returns recap data via ToolMessage.
    """
    logger.info("propose_booking tool: slot_number=%d", slot_number)

    if not state.offered_slots:
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content="ERROR: no slots available to select. Check availability first.",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    if slot_number < 1 or slot_number > len(state.offered_slots):
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: invalid slot number {slot_number}. Valid range: 1-{len(state.offered_slots)}.",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    selected_slot = state.offered_slots[slot_number - 1]

    provider_name = "the doctor"
    fetched_provider_name = None  # the real name, for the voice fixed recap
    provider_specialization = ""
    service_name = "the service"
    try:
        async with get_http_client() as client:
            prov_response = await client.get(f"/providers/{state.provider_id}")
            if prov_response.is_success:
                prov_data = prov_response.json()
                provider_name = prov_data["name"]
                fetched_provider_name = provider_name
                provider_specialization = prov_data.get("specialization", "")
            if state.service_id:
                svc_response = await client.get(f"/services/{state.service_id}")
                if svc_response.is_success:
                    service_name = svc_response.json()["name"]
    except Exception:
        pass

    spec_suffix = f" ({provider_specialization})" if provider_specialization else ""
    date_str = state.date.isoformat() if state.date else "unknown"

    return Command(
        update={
            "messages": [
                ToolMessage(
                    content=(
                        f"Appointment recap:\n"
                        f"- Name: {state.user_name}\n"
                        f"- Doctor: {provider_name}{spec_suffix}\n"
                        f"- Service: {service_name}\n"
                        f"- Date: {date_str}\n"
                        f"- Time: {selected_slot['start_time']} - {selected_slot['end_time']} IST\n\n"
                        f"Say 'yes' to confirm, or pick another slot."
                    ),
                    tool_call_id=tool_call_id,
                    # Voice: the graph may speak the recap itself from this
                    # proposal data (it still checks it against the stored state).
                    artifact=(
                        {
                            FIXED_REPLY_REASON_KEY: BOOKING_RECAP_REASON,
                            "provider_name": fetched_provider_name,
                            "date": state.date.isoformat() if state.date else None,
                            "start_time": selected_slot.get("start_time"),
                        }
                        if state.channel == "voice"
                        else None
                    ),
                )
            ],
            "selected_slot": selected_slot,
            "proposed_at_turn": state.turn_count,
            "new_booking_started": True,
        }
    )


@tool
async def confirm_booking(
    tool_call_id: Annotated[str, InjectedToolCallId],
    state: Annotated[Any, InjectedState],
) -> Command:
    """
    Confirm and create the booking for the selected slot.

    Requires user_id and selected_slot in state. Posts the appointment.
    On 409 (slot taken): refresh availability, clear selected_slot, and
    return error with refreshed slots.
    On success: set state booking; keep provider_id, service_id, date
    (an additional booking the caller explicitly asks for can reuse them; an
    existing booking is never changed or cancelled here); clear offered_slots
    and selected_slot. Keep user_id/name/phone.
    """
    logger.info("confirm_booking tool called, provider_id=%s, service_id=%s", state.provider_id, state.service_id)

    if state.user_id is None:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: register the user first.", tool_call_id=tool_call_id)]}
        )

    if state.selected_slot is None:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: no slot selected. Propose a slot first.", tool_call_id=tool_call_id)]}
        )

    # Confirm must happen on a LATER turn than propose (strictly > proposed_at_turn).
    # proposed_at_turn defaults to 0, so also error if no proposal has been made.
    if state.proposed_at_turn <= 0 or state.turn_count <= state.proposed_at_turn:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: ask the user to confirm first.", tool_call_id=tool_call_id)]}
        )

    # Require explicit affirmation from the caller
    if not is_affirmation(state.last_user_message):
        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=(
                            "ERROR: The caller has not clearly said yes. "
                            "Tell them to reply 'yes' to confirm this booking, or say what they want to change."
                        ),
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )

    slot_date = state.date
    if slot_date is None:
        return Command(
            update={"messages": [ToolMessage(content="ERROR: no date set. Check availability first.", tool_call_id=tool_call_id)]}
        )

    start_time = datetime.combine(
        slot_date, time.fromisoformat(state.selected_slot["start_time"])
    ).replace(tzinfo=IST)
    end_time = datetime.combine(
        slot_date, time.fromisoformat(state.selected_slot["end_time"])
    ).replace(tzinfo=IST)

    request = BookingRequest(
        user_id=state.user_id,
        provider_id=state.provider_id,
        service_id=state.service_id,
        start_time=start_time,
        end_time=end_time,
    )

    try:
        booking = await create_booking_backend(request)

        # Enrich booking with provider/service names for the UI
        provider_name = "Unknown"
        specialization = "Unknown"
        service_name = "Unknown"
        logger.info(f"Enriching booking for provider_id={state.provider_id}, service_id={state.service_id}")
        try:
            async with get_http_client() as client:
                # Fetch provider details
                prov_response = await client.get(f"/providers/{state.provider_id}")
                logger.info(f"Provider response: status={prov_response.status_code}, success={prov_response.is_success}")
                if prov_response.is_success:
                    prov_data = prov_response.json()
                    provider_name = prov_data.get("name", "Unknown")
                    specialization = prov_data.get("specialization", "Unknown")
                    logger.info(f"Provider data: name={provider_name}, specialization={specialization}")

                # Fetch service details
                svc_response = await client.get(f"/services/{state.service_id}")
                logger.info(f"Service response: status={svc_response.status_code}, success={svc_response.is_success}")
                if svc_response.is_success:
                    svc_data = svc_response.json()
                    service_name = svc_data.get("name", "Unknown")
                    logger.info(f"Service data: name={service_name}")
        except Exception as enrich_error:
            logger.warning("Failed to enrich booking with provider/service names: %s", enrich_error, exc_info=True)

        # Ensure start_time and end_time have Asia/Kolkata offset (+05:30)
        # The backend returns timezone-aware or naive UTC; normalize to IST
        start_time_ist = booking.start_time
        end_time_ist = booking.end_time
        if start_time_ist.tzinfo is None:
            start_time_ist = start_time_ist.replace(tzinfo=ZoneInfo("UTC"))
        if end_time_ist.tzinfo is None:
            end_time_ist = end_time_ist.replace(tzinfo=ZoneInfo("UTC"))
        start_time_ist = start_time_ist.astimezone(IST)
        end_time_ist = end_time_ist.astimezone(IST)

        enriched_booking = BookingEnriched(
            appointment_id=booking.appointment_id,
            provider_id=booking.provider_id,
            provider_name=provider_name,
            specialization=specialization,
            service_id=booking.service_id,
            service_name=service_name,
            start_time=start_time_ist.isoformat(),
            end_time=end_time_ist.isoformat(),
            status=booking.status,
        )
        logger.info("Enriched booking: %s", enriched_booking.model_dump())

        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=(
                            f"Booking created: appointment_id={booking.appointment_id}. "
                            f"Status: pending doctor approval."
                        ),
                        tool_call_id=tool_call_id,
                        # Voice: the graph may speak the confirmation itself from the
                        # booking_summary stored in this same update.
                        artifact=(
                            {FIXED_REPLY_REASON_KEY: BOOKING_CONFIRMED_REASON}
                            if state.channel == "voice"
                            else None
                        ),
                    )
                ],
                "booking": enriched_booking.model_dump(),
                # Persists for the rest of the call/chat (booking is cleared each turn)
                "booked_this_call": True,
                # Voice: until a new booking flow starts, a bare closing reply ends the call
                "new_booking_started": False,
                # Voice: kept for the rest of the call (booking itself is cleared each
                # turn) so a confirmation the caller never heard can be restated.
                **(
                    {
                        "booking_summary": {
                            "provider_name": provider_name,
                            "date": slot_date.isoformat(),
                            "start_time": state.selected_slot["start_time"],
                            "status": "pending",
                        }
                    }
                    if state.channel == "voice"
                    else {}
                ),
                # Keep provider_id, service_id, date in state. They are only reused for an
                # additional booking the caller explicitly asks for; an existing booking is
                # never changed or cancelled (graph.py answers such requests with a fixed reply).
                "offered_slots": [],
                "selected_slot": None,
            }
        )

    except Exception as e:
        logger.error("Booking failed: %s", e)
        error_msg = str(e)
        if "no longer available" in error_msg.lower() or "409" in error_msg:
            warning = "Sorry, that slot was just taken. Please pick another."
            try:
                if state.provider_id and state.service_id and state.date:
                    request = AvailabilityRequest(
                        provider_id=state.provider_id,
                        service_id=state.service_id,
                        date=state.date,
                    )
                    response = await check_availability_backend(request)

                    if not response.slots:
                        date_str = state.date.isoformat()
                        return Command(
                            update={
                                "messages": [
                                    ToolMessage(
                                        content=f"{warning} No slots left for {date_str}.",
                                        tool_call_id=tool_call_id,
                                    )
                                ],
                                "selected_slot": None,
                                "offered_slots": [],
                                "availability": response.model_dump(),
                            }
                        )

                    slots_text = "\n".join(
                        f"{i+1}. {slot.start_time} - {slot.end_time} IST"
                        for i, slot in enumerate(response.slots)
                    )
                    offered_slots = [
                        {"start_time": s.start_time, "end_time": s.end_time}
                        for s in response.slots
                    ]
                    return Command(
                        update={
                            "messages": [
                                ToolMessage(
                                    content=(
                                        f"{warning}\n\n"
                                        f"Remaining available slots for {state.date}:\n"
                                        f"{slots_text}\n\n"
                                        f"Select a slot by number (1-{len(response.slots)})."
                                    ),
                                    tool_call_id=tool_call_id,
                                )
                            ],
                            "selected_slot": None,
                            "offered_slots": offered_slots,
                            "availability": response.model_dump(),
                        }
                    )
            except Exception as refresh_error:
                logger.error("Availability refresh failed: %s", refresh_error)

            return Command(
                update={
                    "messages": [
                        ToolMessage(
                            content=f"{warning} No refreshed slots available.",
                            tool_call_id=tool_call_id,
                        )
                    ],
                    "selected_slot": None,
                    "offered_slots": [],
                }
            )

        return Command(
            update={
                "messages": [
                    ToolMessage(
                        content=f"ERROR: booking failed: {error_msg}",
                        tool_call_id=tool_call_id,
                    )
                ],
            }
        )


# List of all booking tools for the ToolNode
TOOLS = [
    register_user,
    list_providers,
    check_availability,
    propose_booking,
    confirm_booking,
]