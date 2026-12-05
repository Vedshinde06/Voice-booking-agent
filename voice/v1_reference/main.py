import asyncio
import logging
import re
import time
import unicodedata

from dotenv import load_dotenv
from langchain_core.messages import AIMessageChunk, ToolMessage

from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, AgentStateChangedEvent, ConversationItemAddedEvent, ErrorEvent, TurnHandlingOptions, UserStateChangedEvent, inference
from livekit.agents.llm import ChatMessage
from livekit.agents.metrics import LLMMetrics
from livekit.plugins import langchain as lk_langchain

from config import settings
from langchain_agent import create_clinic_agent_for_session
from langchain_agent.tools import SessionContext
from voice_agent.call_logging import CallLogger, bind_call_logger, diagnostic_stream, metrics_to_event
from voice_agent.idle_policy import IdlePolicy

_ = load_dotenv()
logger = logging.getLogger(__name__)

IDLE_NUDGE_TEXT = "Are you still there?"
GOODBYE_TEXT = "Goodbye. Thank you for calling."
AGENT_RECURSION_LIMIT = 32
_REFERENCE_RE = re.compile(r"\b(?:BK-[A-F0-9]{32}|SL-[A-F0-9]{24})\b", re.IGNORECASE)
_TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|\s*UTC|[+-]\d{2}:?\d{2})?)?\b",
    re.IGNORECASE,
)
_REPEATED_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def sanitize_for_tts(text: str) -> str:
    """Remove markdown and internal booking details from text sent to speech."""
    # First: normalize curly quotes and dashes explicitly (before any other cleanup)
    _CURLY_MAP = str.maketrans({
        "\u2018": "'",  # left single quote
        "\u2019": "'",  # right single quote
        "\u201c": '"',  # left double quote
        "\u201d": '"',  # right double quote
        "\u2014": ", ",  # em dash
        "\u2013": " - ",  # en dash
        "\u2026": " ",  # horizontal ellipsis
    })
    cleaned = text.translate(_CURLY_MAP)

    # Remove markdown and internal booking details
    lines = [line for line in cleaned.splitlines() if line.count("|") < 2]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*(?:[-+]\s+|\d+\.\s+)", "", cleaned)
    cleaned = _REFERENCE_RE.sub(" ", cleaned)
    cleaned = _TIMESTAMP_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\bUTC\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[#*_`~>|]", "", cleaned)

    # Remove zero-width spaces and invisible chars
    cleaned = re.sub(r"[\u200b-\u200d\ufeff]", "", cleaned)

    # Remove garbled punctuation sequences (…… … ... --- ___ ===)
    cleaned = re.sub(r"[.]{3,}|\u2026{2,}|\u2025{2,}|[-_]{3,}|[=]{3,}", " ", cleaned)

    # Remove only symbols (S*), control chars (C*), and punctuation (P*) not already normalized,
    # keeping letters (L*), marks (M*), numbers (N*), and spaces.
    # We explicitly keep ASCII punctuation that's useful for TTS.
    def _is_allowed_char(ch: str) -> bool:
        if ch == "\n" or ch == "\t" or ch == " ":
            return True
        cat = unicodedata.category(ch)
        # Allow letters, marks, numbers, and spaces
        if cat.startswith("L") or cat.startswith("M") or cat.startswith("N") or cat == "Zs":
            return True
        # Allow common ASCII punctuation that we want to keep for TTS
        if ch in ",.!?;:'\"-()[]{}":
            return True
        return False

    cleaned = "".join(ch for ch in cleaned if _is_allowed_char(ch))

    # Collapse runs of 3+ identical words (case-insensitive) to a single word.
    # Runs of 1 or 2 words are kept unchanged.
    words = cleaned.split()
    if not words:
        cleaned = ""
    else:
        deduped = []
        prev_word = words[0].lower()
        run_length = 1
        deduped.append(words[0])
        for w in words[1:]:
            if w.lower() == prev_word:
                run_length += 1
            else:
                prev_word = w.lower()
                run_length = 1
            if run_length == 1 or run_length == 2:
                deduped.append(w)
            elif run_length == 3:
                # Replace the 2nd word with the current one (effectively keeping only 1)
                # We already have 2 words in deduped for this run, remove the last one
                deduped.pop()
            # For run_length > 3, skip entirely
        cleaned = " ".join(deduped)

    # Remove common LLM filler patterns (with optional trailing punctuation)
    # Fillers: uh, um, hmm. Do NOT include sorry, oops, er, ah
    cleaned = re.sub(r"\b(?:uh+|um+|hmm+)\b[,\s]*", "", cleaned, flags=re.IGNORECASE)

    # Clean up any leftover double spaces and leading/trailing commas
    cleaned = re.sub(r"\s+,", ",", cleaned)
    cleaned = re.sub(r",\s*,", ",", cleaned)
    cleaned = re.sub(r"^\s*,\s*", "", cleaned)

    sentences = _REPEATED_SENTENCE_RE.split(cleaned)
    unique_sentences: list[str] = []
    for sentence in sentences:
        normalized = " ".join(sentence.split()).casefold()
        if normalized and (not unique_sentences or normalized != " ".join(unique_sentences[-1].split()).casefold()):
            unique_sentences.append(sentence)
    return " ".join(" ".join(unique_sentences).split())


def _is_tool_token(item: object) -> bool:
    """True for the (ToolMessage, metadata) pairs astream emits from the tools node."""
    return isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], ToolMessage)


class SpeechOnlyGraph:
    """Wraps the graph so tool return values never reach TTS."""

    def __init__(self, graph: object, call_logger: CallLogger) -> None:
        self._graph = graph
        self._call_logger = call_logger

    def astream(self, *args: object, **kwargs: object):
        config = kwargs.get("config")
        config_index = 1
        if len(args) > config_index:
            config = args[config_index]
        config = dict(config or {})
        config.setdefault("recursion_limit", AGENT_RECURSION_LIMIT)
        if len(args) > config_index:
            args = (*args[:config_index], config, *args[config_index + 1 :])
        else:
            kwargs["config"] = config
        try:
            inner = self._graph.astream(*args, **kwargs)
        except BaseException as exc:
            self._call_logger.record_exception(exc)
            self._call_logger.record_stream_ended("error")
            raise

        async def _filtered():
            with bind_call_logger(self._call_logger):
                pending_text = ""
                pending_item: object | None = None
                pending_token: AIMessageChunk | None = None
                last_sentence: str | None = None

                def emit_safe_text(
                    raw: str, source_item: object, source_token: AIMessageChunk
                ) -> object | None:
                    nonlocal last_sentence
                    safe_text = sanitize_for_tts(raw)
                    if not safe_text:
                        return None
                    sentences = _REPEATED_SENTENCE_RE.split(safe_text)
                    if last_sentence and sentences:
                        if " ".join(sentences[0].split()).casefold() == last_sentence:
                            sentences = sentences[1:]
                    safe_text = " ".join(" ".join(sentences).split())
                    if not safe_text:
                        return None
                    emitted_sentences = _REPEATED_SENTENCE_RE.split(safe_text)
                    last_sentence = " ".join(emitted_sentences[-1].split()).casefold()
                    self._call_logger.record_tts_text(safe_text)
                    # Ensure emitted text ends with a single space for proper concatenation
                    # across chunk boundaries (downstream adapter joins chunks directly).
                    if not safe_text.endswith(" "):
                        safe_text = safe_text + " "
                    sanitized = source_token.model_copy(update={"content": safe_text})
                    if isinstance(source_item, tuple):
                        return (sanitized, *source_item[1:])
                    return sanitized

                async for item in inner:
                    if _is_tool_token(item):
                        if pending_text and pending_item is not None and pending_token is not None:
                            safe_item = emit_safe_text(pending_text, pending_item, pending_token)
                            if safe_item is not None:
                                yield safe_item
                            pending_text = ""
                            pending_item = None
                            pending_token = None
                        continue
                    token = item[0] if isinstance(item, tuple) and item else item
                    if isinstance(token, AIMessageChunk):
                        chunk_text = token.text
                        if chunk_text:
                            pending_text += chunk_text
                            pending_item = item
                            pending_token = token
                            pieces = _REPEATED_SENTENCE_RE.split(pending_text)
                            if len(pieces) > 1:
                                complete_pieces = pieces[:-1]
                                remainder = pieces[-1]
                                if complete_pieces and re.search(
                                    r"\b(?:Dr|Mr|Mrs|Ms|Prof)\.$",
                                    complete_pieces[-1],
                                    flags=re.IGNORECASE,
                                ):
                                    remainder = f"{complete_pieces.pop()} {remainder}"
                                completed_text = " ".join(complete_pieces)
                                pending_text = remainder
                                if completed_text:
                                    safe_item = emit_safe_text(completed_text, item, token)
                                    if safe_item is not None:
                                        yield safe_item
                            continue
                        if pending_text and pending_item is not None and pending_token is not None:
                            safe_item = emit_safe_text(pending_text, pending_item, pending_token)
                            if safe_item is not None:
                                yield safe_item
                            pending_text = ""
                            pending_item = None
                            pending_token = None
                    yield item
                if pending_text and pending_item is not None and pending_token is not None:
                    safe_item = emit_safe_text(pending_text, pending_item, pending_token)
                    if safe_item is not None:
                        yield safe_item

        return diagnostic_stream(self._call_logger, _filtered())


class ClinicAgent(Agent):
    """Outpatient clinic appointment voice agent."""

    def __init__(self, call_logger: CallLogger, graph: object, session_context: SessionContext) -> None:
        super().__init__(
            instructions="You are the outpatient clinic appointment voice assistant. Follow the scheduling and medical safety rules in your system prompt.",
            llm=lk_langchain.LLMAdapter(
                graph=SpeechOnlyGraph(graph, call_logger),
                context=session_context,
            ),
        )


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: agents.JobContext):
    call_started_at = time.monotonic()
    call_logger = CallLogger(ctx.room.name)
    ctx.add_shutdown_callback(call_logger.close)
    call_logger.record("call_started")
    session = AgentSession(
        stt=inference.STT(model=settings.stt_model, language=settings.stt_language),
        tts=inference.TTS(
            model="inworld/inworld-tts-2",
            voice="Ashley",
        ),
        user_away_timeout=settings.user_away_timeout,
        turn_handling=TurnHandlingOptions(
            turn_detection=inference.TurnDetector(),
            endpointing={
                "mode": "fixed",
                "min_delay": settings.endpointing_min_delay,
                "max_delay": settings.endpointing_max_delay,
            },
            preemptive_generation={"enabled": settings.preemptive_generation},
        ),
    )

    agent_state = "initializing"
    caller_state = "listening"
    last_agent_finished_at: float | None = None
    unanswered_nudges = 0
    session_closed = asyncio.Event()

    @session.on("agent_state_changed")
    def _on_agent_state_changed(event: AgentStateChangedEvent) -> None:
        nonlocal agent_state, last_agent_finished_at
        old_state = agent_state
        agent_state = str(event.new_state)
        if old_state == "speaking" and agent_state != "speaking":
            last_agent_finished_at = time.monotonic()

    @session.on("user_state_changed")
    def _on_user_state_changed(event: UserStateChangedEvent) -> None:
        nonlocal caller_state, unanswered_nudges, last_agent_finished_at
        caller_state = str(event.new_state)
        if caller_state == "speaking":
            unanswered_nudges = 0
            last_agent_finished_at = None

    @session.on("close")
    def _on_session_close(*_: object) -> None:
        session_closed.set()

    @session.on("user_input_transcribed")
    def _on_transcript(event: object) -> None:
        if not getattr(event, "is_final", False):
            return
        call_logger.set_turn(call_logger.turn + 1)
        transcript = getattr(event, "transcript", "")
        call_logger.record("caller_transcript", text=call_logger.redact_transcript(str(transcript)))

    def _on_llm_metrics(metric: LLMMetrics) -> None:
        if not isinstance(metric, LLMMetrics):
            return
        values = {"llm_total": metric.duration}
        event_payload = metrics_to_event(
            call_id=call_logger.call_id,
            turn=call_logger.turn,
            event_type="latency",
            metrics=values,
        )
        call_logger.record(
            "latency",
            timestamp=event_payload["timestamp"],
            metrics=event_payload["metrics"],
        )

    @session.on("conversation_item_added")
    def _on_conversation_item(event: ConversationItemAddedEvent) -> None:
        item = event.item
        if not isinstance(item, ChatMessage):
            return
        values = item.metrics or {}
        if item.role == "user":
            user_latency = {
                "eou_delay": values.get("end_of_turn_delay"),
                # For streaming STT, LiveKit reports this end-of-speech to transcript delay.
                "stt_duration": values.get("transcription_delay"),
            }
            user_latency = {key: value for key, value in user_latency.items() if value is not None}
            if user_latency:
                call_logger.record("latency", metrics=user_latency)
            return
        if item.role != "assistant":
            return
        text = item.text_content
        if text:
            call_logger.record_tts_text(text, final=True)
        assistant_latency = {
            "llm_ttft": values.get("llm_node_ttft"),
            "tts_ttfb": values.get("tts_node_ttfb"),
            "total_e2e": values.get("e2e_latency"),
        }
        assistant_latency = {key: value for key, value in assistant_latency.items() if value is not None}
        if assistant_latency:
            call_logger.record("latency", metrics=assistant_latency)

    @session.on("error")
    def _on_session_error(event: ErrorEvent) -> None:
        error = getattr(event, "error", event)
        try:
            if isinstance(error, BaseException):
                call_logger.record_exception(error)
            else:
                call_logger.record_exception(RuntimeError(str(error)))
        except Exception:
            pass

    graph = create_clinic_agent_for_session()
    session_context = SessionContext(session_id=ctx.room.name)
    agent = ClinicAgent(call_logger, graph, session_context)
    agent_llm = agent.llm
    if agent_llm is not None and hasattr(agent_llm, "on"):
        agent_llm.on("metrics_collected", _on_llm_metrics)

    try:
        await session.start(agent=agent, room=ctx.room)
    except BaseException as exc:
        call_logger.record_exception(exc)
        raise

    try:
        await session.generate_reply(user_input="Greet the caller as the clinic appointment assistant and ask how you can help with an appointment.")
    except BaseException as exc:
        call_logger.record_exception(exc)
        raise

    if last_agent_finished_at is None and agent_state in {"idle", "listening"}:
        last_agent_finished_at = time.monotonic()

    while not session_closed.is_set():
        decision = IdlePolicy.decide(
            now=time.monotonic(),
            call_started_at=call_started_at,
            last_agent_finished_at=last_agent_finished_at,
            agent_state=agent_state,
            caller_state=caller_state,
            unanswered_nudges=unanswered_nudges,
            user_away_timeout=settings.user_away_timeout,
            idle_nudge_count=settings.idle_nudge_count,
            max_call_seconds=settings.max_call_seconds,
        )
        if decision.reset_nudges:
            unanswered_nudges = 0

        if decision.action == "nudge":
            unanswered_nudges += 1
            logger.info("Automatic idle nudge sent")
            await session.say(
                IDLE_NUDGE_TEXT,
                allow_interruptions=True,
                add_to_chat_ctx=False,
            ).wait_for_playout()
            last_agent_finished_at = time.monotonic()
        elif decision.action == "goodbye":
            close_reason = (
                "max_call_duration"
                if time.monotonic() - call_started_at >= settings.max_call_seconds
                else "idle_nudge_limit"
            )
            logger.info("Automatically closing call: reason=%s", close_reason)
            await session.say(
                GOODBYE_TEXT,
                allow_interruptions=True,
                add_to_chat_ctx=False,
            ).wait_for_playout()
            session.shutdown()
            break

        try:
            await asyncio.wait_for(session_closed.wait(), timeout=0.2)
        except TimeoutError:
            pass


if __name__ == "__main__":
    agents.cli.run_app(server)
