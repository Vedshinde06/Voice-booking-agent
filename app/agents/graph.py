"""
LangGraph workflow for the booking conversation.

New LLM-driven flow:
    START -> chat_node -> (tools_condition) -> ToolNode(TOOLS) -> chat_node -> ... -> END

chat_node calls the Groq chat model bound to TOOLS (parallel tool calls disabled).
The ToolNode applies Command state updates returned by the tools.
Tool-call loops are capped at 6 per user turn; if exceeded, the turn ends with an
apology message.
"""
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.types import Command

from app.agents.state import BookingConversationState
from app.observability.logging_config import get_logger
from app.prompts.booking import build_system_prompt
from app.services.doctor_cache import (
    extract_doctor_names,
    get_doctor_cache,
    get_doctors,
    normalise_name,
    validate_doctor_name,
)
from app.services.provider_resolver import (
    describe_choice,
    ordered_providers,
    resolve_provider,
)
from app.tools.booking_tools import (
    FIXED_REPLY_KEY,
    FIXED_REPLY_REASON_KEY,
    REGISTERED_DOCTOR_LIST_REASON,
    SLOT_OFFER_REASON,
    BOOKING_RECAP_REASON,
    BOOKING_CONFIRMED_REASON,
    TOOLS,
)
from app.utils.spoken import mentions_time, speak_hhmm, spoken_day
from app.utils.consent import (
    is_bare_affirmation,
    is_closing_reply,
    is_modify_request,
    mentions_booking,
)
from app.utils.phone import PHONE_LENGTH, extract_digits, normalize_phone, strip_prefix

logger = get_logger(__name__)

# Voice: the one-sentence goodbye spoken before the worker ends the call.
VOICE_GOODBYE_TEXT = "Thank you for calling, have a great day, goodbye!"
# Voice: added after a booking confirmation if the model did not ask it.
ANYTHING_ELSE_QUESTION = "Is there anything else I can help you with?"

# Global variable to hold the compiled graph (initialized at startup)
booking_graph: CompiledStateGraph | None = None

MAX_TOOL_CALLS_PER_TURN = 6

BOOKING_RESTATE_REASON = "booking_restate"
NO_MODIFY_REASON = "no_modify"
# Fixed reply when the caller asks to change or cancel a booking made in this call.
NO_MODIFY_TEXT = (
    "I can't change or cancel an existing booking on this call. Please contact the "
    "clinic directly to change or cancel it. Would you like to book another appointment?"
)

IST = ZoneInfo("Asia/Kolkata")

# Fixed voice replies: reason -> the one tool whose result may carry it.
_FIXED_REPLY_TOOLS = {
    "readback": "register_user",
    REGISTERED_DOCTOR_LIST_REASON: "register_user",
    SLOT_OFFER_REASON: "check_availability",
    BOOKING_RECAP_REASON: "propose_booking",
    BOOKING_CONFIRMED_REASON: "confirm_booking",
}


def _build_messages(
    state: BookingConversationState,
    doctor_block: str = "",
    choice_line: str = "",
    phone_line: str = "",
) -> list[SystemMessage | AIMessage | ToolMessage]:
    """Build the message list: system prompt + trimmed conversation history.

    The doctor block is built fresh for this turn, so a cold or failed load
    cannot persist across checkpointed turns. Trims to the last ~12 messages,
    never splitting an AI tool call from its ToolMessage(s). The system prompt
    is always included. Ensures the trimmed history never starts with a
    ToolMessage.
    """
    system_prompt = build_system_prompt(state, state.channel)
    if doctor_block:
        system_prompt += "\n\n" + doctor_block
    if choice_line:
        system_prompt += "\n\n" + choice_line
    if phone_line:
        system_prompt += "\n\n" + phone_line
    messages: list = [SystemMessage(content=system_prompt)]

    # Take the last 12 messages from history, but ensure we don't split a
    # tool-call / ToolMessage pair. Walk backward from the end.
    history = list(state.messages)
    trimmed: list = []
    i = len(history) - 1
    count = 0
    # Track indices of messages we've already included (to avoid duplicates)
    included_indices: set = set()
    
    while i >= 0 and count < 12:
        # Skip if already included via ToolMessage lookback
        if i in included_indices:
            i -= 1
            continue
            
        msg = history[i]
        trimmed.insert(0, msg)
        included_indices.add(i)
        count += 1
        
        # If this message is a ToolMessage, make sure its preceding tool-call
        # AIMessage is also included (look backward for it).
        if isinstance(msg, ToolMessage):
            j = i - 1
            while j >= 0 and count < 12:
                if j in included_indices:
                    j -= 1
                    continue
                prev = history[j]
                if isinstance(prev, AIMessage) and getattr(prev, "tool_calls", None):
                    trimmed.insert(0, prev)
                    included_indices.add(j)
                    count += 1
                    break
                j -= 1
        i -= 1

    # Ensure trimmed history doesn't start with a ToolMessage.
    # If it does, drop leading ToolMessages until we hit a non-ToolMessage.
    while trimmed and isinstance(trimmed[0], ToolMessage):
        trimmed.pop(0)

    messages.extend(trimmed)
    return messages


async def chat_node(state: BookingConversationState) -> Command:
    """Chat node, plus the voice end-of-call rule around the LLM step.

    Voice only: after a booking is confirmed the reply asks if the caller needs
    anything else (awaiting_anything_else=True). On the next turn, a decline,
    thanks or goodbye gets one short goodbye with end_call=True and the LLM is
    not called. Any other message clears the flag and the turn runs normally.

    The goodbye also applies after a booking confirmed on this call until a new
    booking flow starts (new_booking_started), even if a non-closing message such
    as "Hello?" came in between and cleared awaiting_anything_else.
    """
    if (
        state.channel == "voice"
        and state.booking is None
        and (
            state.awaiting_anything_else
            or (state.booked_this_call and not state.new_booking_started)
        )
        and is_closing_reply(state.last_user_message)
    ):
        logger.info("voice call closing after booking: turn=%d", state.turn_count)
        return Command(
            goto=END,
            update={
                "messages": [AIMessage(content=VOICE_GOODBYE_TEXT)],
                "awaiting_anything_else": False,
                "end_call": True,
            },
        )

    if (
        state.booked_this_call
        and state.booking is None
        and _turn_first_step(state)
        and is_modify_request(state.last_user_message)
    ):
        # Voice and chat: bookings cannot be changed or cancelled here. On voice the
        # anything-else flag stays set, so "no thanks" / "goodbye" still ends the call.
        logger.info("fixed reply, model call skipped, reason=%s", NO_MODIFY_REASON)
        update: dict = {"messages": [AIMessage(content=NO_MODIFY_TEXT)]}
        if state.channel == "voice":
            update["awaiting_anything_else"] = True
        return Command(goto=END, update=update)

    if (
        state.channel == "voice"
        and state.awaiting_anything_else
        and state.booking is None
        and is_bare_affirmation(state.last_user_message)
        and _last_ai_text(state) != NO_MODIFY_TEXT  # "yes" to "book another?" -> model
    ):
        restate = _booking_restate_text(state.booking_summary, datetime.now(IST).date())
        if restate is not None:
            # The caller said only "yes" to "anything else?": most likely they never
            # heard the confirmation. Restate it and keep the flag, so a following
            # "no thanks" / "goodbye" still ends the call.
            logger.info("fixed reply, model call skipped, reason=%s", BOOKING_RESTATE_REASON)
            return Command(
                goto=END,
                update={
                    "messages": [AIMessage(content=restate)],
                    "awaiting_anything_else": True,
                },
            )

    if state.channel == "voice":
        fixed = await _fixed_voice_reply(state)
        if fixed is not None:
            reply, reason = fixed
            logger.info("fixed reply, model call skipped, reason=%s", reason)
            command = Command(goto=END, update={"messages": [AIMessage(content=reply)]})
            return _apply_voice_anything_else(command, state)

    command = await _chat_node_llm(state)
    if state.channel != "voice":
        return command
    return _apply_voice_anything_else(command, state)


async def _fixed_voice_reply(state: BookingConversationState) -> tuple[str, str] | None:
    """The fixed reply for this voice step, as (text, reason), or None for the model.

    - readback: the exact sentence register_user put in its artifact.
    - registered_doctor_list: "you're all set" plus the doctor list, built from
      ordered_providers(); None (model as today) if no doctors can be loaded.
    - slot_offer: up to 3 slots from offered_slots; None (model as today) if
      the caller named a time or time of day, or no slot can be spoken.
    - booking_recap: the proposal just stored (doctor, day, time); None (model
      as today) if any part is missing or does not match the stored proposal.
    The doctor-name guard is not run: these replies hold no model text.
    """
    request = _fixed_reply_request(state)
    if request is None:
        return None
    reason, text = request
    if reason == REGISTERED_DOCTOR_LIST_REASON:
        try:
            doctors = await get_doctors()
        except Exception as e:  # noqa: BLE001 - fall back to the model
            logger.error("fixed reply skipped, doctors not loaded: %s", type(e).__name__)
            return None
        text = _registered_doctor_list_text(state.user_name, doctors)
    elif reason == SLOT_OFFER_REASON:
        if mentions_time(state.last_user_message):
            return None  # the model picks the slots nearest what they asked for
        text = _slot_offer_text(state.offered_slots, state.date, datetime.now(IST).date())
    elif reason == BOOKING_CONFIRMED_REASON:
        # Only for a booking created in this step (booking is set only that turn).
        if state.booking is None:
            return None
        text = _booking_confirmed_text(state.booking_summary, datetime.now(IST).date())
    elif reason == BOOKING_RECAP_REASON:
        text = _booking_recap_text(_last_tool_artifact(state), state, datetime.now(IST).date())
    if not text:
        return None
    return text, reason


def _doctor_title(name: str) -> str:
    """'Dr. Name', without doubling an honorific the stored name already has."""
    name = (name or "").strip()
    if re.match(r"(?i)^(dr\b|doctor\b)", name):
        return name
    return f"Dr. {name}"


def _registered_doctor_list_text(user_name: str | None, doctors) -> str | None:
    """'Great, you're all set, <first>! Which doctor would you like to see: <list>?'

    The list is ordered_providers(), each 'Dr. Name for Specialty', joined with
    commas and 'or' before the last. None when there are no doctors.
    """
    ordered = ordered_providers(doctors or [])
    parts = [
        f"{_doctor_title(_provider_attr(d, 'name'))} for {_provider_attr(d, 'specialization')}"
        for d in ordered
    ]
    if not parts:
        return None
    listed = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} or {parts[-1]}"
    first_name = (user_name or "").strip().split(" ")[0] if (user_name or "").strip() else ""
    greeting = f"Great, you're all set, {first_name}!" if first_name else "Great, you're all set!"
    return f"{greeting} Which doctor would you like to see: {listed}?"


def _slot_offer_text(offered_slots, slot_date, today) -> str | None:
    """'Here are the open times for <day>: <t1>, <t2> or <t3>. Which one works for you?'

    At most the first 3 slots (offered_slots order is kept, so "the second
    one" on the next turn means the same slot). None if nothing can be spoken.
    """
    if not offered_slots or slot_date is None:
        return None
    times = [speak_hhmm(str((s or {}).get("start_time", ""))) for s in offered_slots[:3]]
    if not times or any(t is None for t in times):
        return None
    listed = times[0] if len(times) == 1 else f"{', '.join(times[:-1])} or {times[-1]}"
    return (
        f"Here are the open times for {spoken_day(slot_date, today)}: {listed}. "
        "Which one works for you?"
    )


def _turn_first_step(state: BookingConversationState) -> bool:
    """True on the turn's first step: nothing after the caller's latest message yet."""
    return bool(state.messages) and isinstance(state.messages[-1], HumanMessage)


def _last_ai_text(state: BookingConversationState) -> str:
    """Text of the latest AI reply in the history ('' if none)."""
    for msg in reversed(state.messages):
        if isinstance(msg, AIMessage) and not msg.tool_calls:
            return msg.content if isinstance(msg.content, str) else ""
    return ""


def _booking_restate_text(summary: dict | None, today) -> str | None:
    """'Your appointment with <Dr. Name> for <day> at <time> is booked and pending
    the doctor's approval. What else can I help you with?'

    Day and time are spoken now (so 'tomorrow' stays right across midnight).
    None (model as today) if any part is missing or unusable.
    """
    parts = _summary_spoken_parts(summary, today)
    if parts is None:
        return None
    doctor, day_words, time_words = parts
    return (
        f"Your appointment with {doctor} for {day_words} at "
        f"{time_words} is booked and pending the doctor's approval. "
        "What else can I help you with?"
    )


def _booking_confirmed_text(summary: dict | None, today) -> str | None:
    """'You're booked with <Dr. Name> for <day> at <time>. It's pending the doctor's
    approval. Is there anything else I can help you with?'

    Ends with ANYTHING_ELSE_QUESTION exactly, so _apply_voice_anything_else sets
    awaiting_anything_else and does not append the question a second time.
    """
    parts = _summary_spoken_parts(summary, today)
    if parts is None:
        return None
    doctor, day_words, time_words = parts
    return (
        f"You're booked with {doctor} for {day_words} at {time_words}. "
        f"It's pending the doctor's approval. {ANYTHING_ELSE_QUESTION}"
    )


def _summary_spoken_parts(summary: dict | None, today) -> tuple[str, str, str] | None:
    """('Dr. Name', spoken day, spoken time) from a booking summary, or None."""
    if not isinstance(summary, dict):
        return None
    name = str(summary.get("provider_name") or "").strip()
    if not name or name.casefold() == "unknown":
        return None
    try:
        day = date.fromisoformat(str(summary.get("date") or ""))
    except ValueError:
        return None
    time_words = speak_hhmm(str(summary.get("start_time") or ""))
    if time_words is None:
        return None
    return _doctor_title(name), spoken_day(day, today), time_words


def _last_tool_artifact(state: BookingConversationState) -> dict:
    last = state.messages[-1] if state.messages else None
    artifact = getattr(last, "artifact", None) if isinstance(last, ToolMessage) else None
    return artifact if isinstance(artifact, dict) else {}


def _booking_recap_text(artifact: dict, state: BookingConversationState, today) -> str | None:
    """'Just to confirm, shall I book <Dr. Name> for <day> at <time>? Please say yes.'

    Built from the proposal propose_booking just stored. None when the doctor
    name, date or time is missing, or the tool's data does not match the
    stored proposal (selected_slot, date), so the model handles it as today.
    """
    name = str(artifact.get("provider_name") or "").strip()
    start = artifact.get("start_time")
    selected = state.selected_slot or {}
    if not name or not start or state.date is None:
        return None
    if selected.get("start_time") != start or artifact.get("date") != state.date.isoformat():
        return None
    time_words = speak_hhmm(str(start))
    if time_words is None:
        return None
    return (
        f"Just to confirm, shall I book {_doctor_title(name)} for "
        f"{spoken_day(state.date, today)} at {time_words}? Please say yes."
    )


def _provider_attr(provider, key: str) -> str:
    if isinstance(provider, dict):
        return str(provider.get(key) or "")
    return str(getattr(provider, key, "") or "")


def _fixed_reply_request(state: BookingConversationState) -> tuple[str, str | None] | None:
    """(reason, text or None) from this step's tool artifact, or None.

    Only when the latest model step made exactly one tool call, of the tool
    that reason belongs to, and its ToolMessage carries that reason in its
    artifact. Anything else
    (errors, other tools, several calls) goes to the model as before.
    """
    messages = list(state.messages)
    if not messages or not isinstance(messages[-1], ToolMessage):
        return None
    last_tool = messages[-1]
    # The model step that made this tool call: the nearest AIMessage before it.
    caller = next((m for m in reversed(messages[:-1]) if isinstance(m, AIMessage)), None)
    tool_calls = list(getattr(caller, "tool_calls", None) or [])
    if len(tool_calls) != 1 or tool_calls[0].get("id") != last_tool.tool_call_id:
        return None
    artifact = last_tool.artifact if isinstance(last_tool.artifact, dict) else {}
    reason = artifact.get(FIXED_REPLY_REASON_KEY)
    if _FIXED_REPLY_TOOLS.get(str(reason or "readback")) != tool_calls[0].get("name"):
        return None
    if reason in (
        REGISTERED_DOCTOR_LIST_REASON,
        SLOT_OFFER_REASON,
        BOOKING_RECAP_REASON,
        BOOKING_CONFIRMED_REASON,
    ):
        return reason, None
    reply = artifact.get(FIXED_REPLY_KEY)
    if not isinstance(reply, str) or not reply:
        return None
    return str(reason or "unknown"), reply


def _apply_voice_anything_else(command: Command, state: BookingConversationState) -> Command:
    """Set or clear awaiting_anything_else on a voice chat_node result.

    A text reply in the turn a booking was confirmed (state.booking is only set
    in that turn) must ask if the caller needs anything else; if the model left
    the question out, it is added. Any other result clears the flag.

    After a booking on this call, a caller message about booking or a doctor, or a
    "yes" to the no-modify "book another?" question, marks a new booking as started.
    """
    update = dict(command.update or {})
    messages = list(update.get("messages") or [])
    last = messages[-1] if messages else None
    is_text_reply = isinstance(last, AIMessage) and not last.tool_calls and bool(last.content)

    if (
        state.booked_this_call
        and state.booking is None
        and not state.new_booking_started
        and (
            mentions_booking(state.last_user_message)
            or (
                is_bare_affirmation(state.last_user_message)
                and _last_ai_text(state) == NO_MODIFY_TEXT
            )
        )
    ):
        update["new_booking_started"] = True

    if state.booking is not None and is_text_reply:
        if isinstance(last.content, str) and "anything else" not in last.content.lower():
            messages[-1] = AIMessage(
                content=f"{last.content.rstrip()} {ANYTHING_ELSE_QUESTION}",
                id=last.id,
            )
            update["messages"] = messages
        update["awaiting_anything_else"] = True
    elif state.booking is None and state.awaiting_anything_else:
        update["awaiting_anything_else"] = False
    elif "new_booking_started" not in update:
        return command

    return Command(goto=command.goto, update=update)


async def _chat_node_llm(state: BookingConversationState) -> Command:
    """LLM with bound tools decides to call a tool or reply to user."""
    logger.info(f"chat_node: turn={state.turn_count}, messages={len(state.messages)}")

    from app.services.llm.client import get_llm_client

    # Load doctors before building the prompt block. The same shared loader is
    # used by the guard later in this turn, so both see the same cache.
    try:
        doctors = await get_doctors()
    except Exception as e:  # noqa: BLE001 - best effort; the guard fails open
        logger.error(
            "Failed to load doctors for system prompt: %s: %s",
            type(e).__name__,
            e,
        )
        doctors = []

    cache = await get_doctor_cache()
    doctor_block = cache.get_system_prompt_block(doctors)

    llm_client = get_llm_client()

    # Cap tool-call loops at MAX_TOOL_CALLS_PER_TURN per user turn.
    # Count tool calls made by the AI in the CURRENT turn only.
    # We track the last user message index, then count AI tool calls after it.
    tool_calls_made = 0
    tool_names_called = []
    
    # Find the last user message (HumanMessage) - everything after it is current turn
    last_user_idx = -1
    for i, msg in enumerate(state.messages):
        if msg.__class__.__name__ == "HumanMessage":
            last_user_idx = i
    
    # Count tool calls in AI messages after the last user message
    for msg in state.messages[last_user_idx + 1:]:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            tool_calls_made += len(msg.tool_calls)
            for tc in msg.tool_calls:
                tool_names_called.append(tc.get("name", "unknown"))

    if tool_calls_made >= MAX_TOOL_CALLS_PER_TURN:
        logger.warning(
            f"Tool call cap reached ({tool_calls_made}), ending turn. Tools called: {tool_names_called}"
        )
        return Command(
            goto=END,
            update={
                "messages": [
                    AIMessage(
                        content="Sorry, something went wrong. Please try again."
                    )
                ],
            },
        )

    # Doctor choice: resolved in code on the turn's first LLM step, kept for
    # the rest of the turn (later steps run after tools may set provider_id).
    first_step = not any(isinstance(m, AIMessage) for m in state.messages[last_user_idx + 1:])
    if not first_step:
        resolved_id = state.resolved_provider_id
    else:
        resolved_id = _resolve_doctor_choice(state, doctors)
    ordered = ordered_providers(doctors)
    resolved = next((d for d in ordered if d.id == resolved_id), None)
    choice_line = describe_choice(resolved) if resolved is not None else ""

    # Voice identity step: phone digits are extracted in code on the turn's
    # first LLM step and kept in state for the rest of the turn.
    phone_update: dict = {}
    phone_line = ""
    if _at_phone_step(state):
        phone_update = _resolve_phone(state) if first_step else {
            "phone_digit_buffer": state.phone_digit_buffer,
            "extracted_phone": state.extracted_phone,
            "phone_digits_heard": state.phone_digits_heard,
        }
        phone_line = _phone_line(phone_update)

    messages = _build_messages(state, doctor_block, choice_line, phone_line)

    try:
        response = await llm_client.ainvoke_with_tools(messages)
    except Exception as e:
        # Log full exception details: type, status code, message, traceback
        error_msg = str(e).lower()
        is_rate_limit = any(
            kw in error_msg
            for kw in [
                "429",
                "rate limit",
                "too many requests",
                "timeout",
                "timed out",
            ]
        )
        # Extract status code if available (Groq exceptions have .status_code or .code)
        status_code = getattr(e, "status_code", None) or getattr(e, "code", None)
        logger.exception(
            f"chat_node LLM error: type={type(e).__name__}, status_code={status_code}, is_rate_limit={is_rate_limit}, message={e}"
        )
        if is_rate_limit:
            raise
        # For non-rate-limit errors, re-raise so they become proper HTTP errors (503/500)
        # instead of returning "Sorry..." as HTTP 200.
        # The checkpointer has already saved state from any tools that ran this turn.
        raise

    if resolved is not None:
        response = _enforce_resolved_provider(response, resolved.id)

    if phone_update:
        response = _enforce_code_phone(
            response,
            phone_update["extracted_phone"],
            phone_update["phone_digits_heard"],
        )

    # Validate response for invalid doctor names
    validated_response = await _validate_and_fix_response(response, state)

    return Command(
        goto=END,
        update={
            "messages": [validated_response],
            "resolved_provider_id": resolved.id if resolved is not None else None,
            **phone_update,
        },
    )


# --- Voice phone extraction ---------------------------------------------------

# Words that mean the caller is saying the readback is wrong.
_REJECTION_WORDS = {"no", "nope", "nah", "wrong", "incorrect", "not", "isnt", "nahi"}
# Words that mean the phone number (not just the name) is the wrong part.
_NUMBER_WORDS = {"number", "phone", "mobile", "digit", "digits"}


def _at_phone_step(state: BookingConversationState) -> bool:
    """The voice identity step: caller not registered yet."""
    return state.channel == "voice" and state.user_id is None


def _words(text: str) -> set[str]:
    lowered = (text or "").lower().replace("'", "").replace("’", "")
    return set(re.findall(r"[a-z]+", lowered))


def _resolve_phone(state: BookingConversationState) -> dict:
    """Extract the caller's phone digits from the latest message, in code.

    - A readback rejection clears the buffer; if it is about the number (or
      carries digits) the old extracted phone is dropped too, so a new number
      fully replaces it. A name-only correction keeps the extracted phone.
    - A message that alone holds a full 10-digit number replaces the buffer.
      Otherwise its digits are joined to the buffer (a number in chunks).
    - Exactly 10 -> extracted_phone. Fewer -> kept in the buffer, no phone.
      More -> buffer cleared, no phone. Digits are never padded or cut.
    """
    message = state.last_user_message or ""
    words = _words(message)
    buffer = state.phone_digit_buffer or ""
    phone = state.extracted_phone
    digits = extract_digits(message)

    if state.pending_identity is not None and words & _REJECTION_WORDS:
        buffer = ""
        if digits or words & _NUMBER_WORDS:
            phone = None

    if digits:
        alone, _ = normalize_phone(digits)
        joined = alone if alone else strip_prefix(buffer + digits)
        phone, heard = normalize_phone(joined)
        if phone is not None:
            buffer = phone
        elif heard > PHONE_LENGTH:
            buffer = ""
        else:
            buffer = joined
    else:
        heard = len(phone) if phone else len(buffer)

    if phone is None and heard:
        logger.info("phone extraction: heard %d digits, no 10-digit number", heard)
    elif phone is not None and digits:
        logger.info("phone extraction: 10-digit number extracted in code")
    return {
        "phone_digit_buffer": buffer,
        "extracted_phone": phone,
        "phone_digits_heard": heard,
    }


def _phone_line(phone_update: dict) -> str:
    """The one context line for this turn's phone extraction result."""
    phone = phone_update.get("extracted_phone")
    if phone:
        return f"Caller's phone, extracted by code: {phone}."
    heard = phone_update.get("phone_digits_heard") or 0
    if heard:
        return f"Heard {heard} digits. Ask the caller to say the full 10-digit number again."
    return ""


def _ask_again_text(heard: int) -> str:
    if heard:
        return (
            f"Sorry, I heard {heard} digits. "
            "Could you please say your full 10-digit phone number again?"
        )
    return "Sorry, I didn't catch your phone number. Could you please say your full 10-digit phone number?"


def _enforce_code_phone(response: AIMessage, phone: str | None, heard: int) -> AIMessage:
    """Make register_user use the phone extracted in code, or not run at all.

    With a 10-digit extracted phone, a register_user call with any other phone
    is rewritten to it. Without one, register_user is dropped and the caller
    is asked for the full number again; no digit is ever guessed or padded.
    """
    tool_calls = list(getattr(response, "tool_calls", None) or [])
    if not any(tc.get("name") == "register_user" for tc in tool_calls):
        return response

    if phone is None:
        logger.warning("register_user blocked: heard %d digits, no 10-digit number", heard)
        kept = [tc for tc in tool_calls if tc.get("name") != "register_user"]
        if kept:
            return response.model_copy(update={"tool_calls": kept})
        return AIMessage(content=_ask_again_text(heard), id=response.id)

    changed = False
    for i, tc in enumerate(tool_calls):
        if tc.get("name") != "register_user":
            continue
        args = dict(tc.get("args") or {})
        if re.sub(r"\D", "", str(args.get("phone") or "")) == phone:
            continue
        logger.warning(
            "register_user phone corrected to the code-extracted number: model_digits=%d",
            len(re.sub(r"\D", "", str(args.get("phone") or ""))),
        )
        args["phone"] = phone
        tool_calls[i] = {**tc, "args": args}
        changed = True
    if not changed:
        return response
    return response.model_copy(update={"tool_calls": tool_calls})


def _at_doctor_choice(state: BookingConversationState) -> bool:
    """The doctor-choice step: user registered, no doctor chosen yet."""
    return state.user_id is not None and state.provider_id is None


def _resolve_doctor_choice(state: BookingConversationState, doctors) -> int | None:
    """Resolve the user's latest message to a provider id at the doctor-choice step."""
    if not doctors or not _at_doctor_choice(state):
        return None
    provider = resolve_provider(state.last_user_message, ordered_providers(doctors))
    if provider is None:
        return None
    logger.info("doctor choice resolved in code: provider_id=%s", provider.id)
    return provider.id


def _enforce_resolved_provider(response: AIMessage, resolved_id: int) -> AIMessage:
    """Make check_availability use the provider resolved in code this turn."""
    tool_calls = list(getattr(response, "tool_calls", None) or [])
    changed = False
    for i, tc in enumerate(tool_calls):
        if tc.get("name") != "check_availability":
            continue
        args = dict(tc.get("args") or {})
        if str(args.get("provider_id")) == str(resolved_id):
            continue
        logger.warning(
            "check_availability provider_id corrected: model=%s resolved=%s",
            args.get("provider_id"),
            resolved_id,
        )
        args["provider_id"] = resolved_id
        tool_calls[i] = {**tc, "args": args}
        changed = True
    if not changed:
        return response
    return response.model_copy(update={"tool_calls": tool_calls})


async def _validate_and_fix_response(response: AIMessage, state: BookingConversationState) -> AIMessage:
    """Validate LLM response for invalid doctor names and replace if needed."""
    # Only validate text responses (not tool calls)
    if response.tool_calls:
        return response

    content = response.content
    if not content:
        return response

    # Fail open: if doctors cannot be loaded, never rewrite the reply.
    try:
        doctors = await get_doctors()
    except Exception:  # noqa: BLE001 - fail open, never rewrite the reply
        logger.error("doctor guard skipped: no doctors loaded")
        return response

    if not doctors:
        logger.error("doctor guard skipped: no doctors loaded")
        return response

    found_names = extract_doctor_names(content)
    if not found_names:
        return response

    user_message = normalise_name(state.last_user_message or "")

    invalid_names = []
    for name in found_names:
        if validate_doctor_name(name, doctors):
            continue

        # Leave names the user themselves mentioned alone.
        name_normalised = normalise_name(name)
        name_parts = name_normalised.split()
        last_name = name_parts[-1] if name_parts else name_normalised
        if user_message and (
            name_normalised in user_message or last_name in user_message
        ):
            continue

        invalid_names.append(name)

    if not invalid_names:
        return response

    for inv_name in invalid_names:
        logger.warning("Invented doctor name in response: %s", inv_name)

    cache = await get_doctor_cache()
    fallback_text = cache.get_fallback_text(state.channel, doctors)
    return AIMessage(content=fallback_text)


def create_booking_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Create and compile the LLM-driven booking conversation graph.

    Flow: START -> chat_node -> (tools_condition) -> ToolNode -> chat_node -> ... -> END
    """
    global booking_graph
    builder = StateGraph(BookingConversationState)

    builder.add_node("chat_node", chat_node)
    builder.add_node("tools", ToolNode(TOOLS))

    builder.add_edge(START, "chat_node")

    # After chat_node, either go to tools (if it made tool calls) or END.
    builder.add_conditional_edges(
        "chat_node",
        tools_condition,
        {
            "tools": "tools",
            "__end__": END,
        },
    )

    # After tools, loop back to chat_node.
    builder.add_edge("tools", "chat_node")

    booking_graph = builder.compile(checkpointer=checkpointer)
    return booking_graph
