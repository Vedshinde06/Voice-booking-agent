"""LiveKit voice worker for the booking agent."""

import asyncio
import logging
import time
from typing import AsyncIterable

from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, AgentStateChangedEvent, TurnHandlingOptions, UserStateChangedEvent, inference
from livekit.agents.llm import LLM, ChatContext

from .config import settings
from .speech_text import speakable_for_tts
from .idle_policy import IdlePolicy
from .backend_client import BackendClient, BUSY_TEXT, ERROR_TEXT
from .fingerprint import fingerprint

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Constants
IDLE_NUDGE_TEXT = "Are you still there?"
GOODBYE_TEXT = "Goodbye. Thank you for calling."
FILLER_TEXT = "One moment. "
GREETING_TEXT = "Hi! I can help you book an appointment. To start, may I have your name and phone number?"


class BookingVoiceAgent(Agent):
    """Voice agent that forwards user speech to backend and speaks the reply."""

    def __init__(self, backend_client: BackendClient) -> None:
        # No LLM instance - we override llm_node entirely
        super().__init__(instructions="")
        self._backend = backend_client

    async def llm_node(self, chat_ctx, tools, model_settings):
        """
        Override the LLM node to:
        1. Get the last user message
        2. Call backend as async task
        3. Yield filler if backend is slow
        4. Yield the speakable reply
        """
        # a) Get the text of the LAST message whose role is "user"
        user_text = ""
        for msg in reversed(chat_ctx.items):
            if msg.role == "user" and msg.text_content:
                user_text = msg.text_content.strip()
                break

        if not user_text:
            # No user message or blank - yield nothing
            return

        # b) Start the backend call as an asyncio task
        session_id = getattr(self, "_session_id", "unknown")
        task = asyncio.create_task(self._backend.chat(user_text, session_id))

        # c) If the task isn't done after FILLER_AFTER_SECONDS, yield FILLER_TEXT once
        filler_yielded = False
        try:
            # Wait for either task completion or filler timeout
            done, pending = await asyncio.wait(
                [task],
                timeout=settings.filler_after_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if task in pending:
                # Task not done yet - yield filler
                filler_yielded = True
                yield FILLER_TEXT
                # Wait for the task to complete
                await task

            # d) Task is done, get result and yield speakable reply
            reply = task.result()
            
            # Post-process: limit slots in response to max 3 for voice
            reply = self._limit_slots_in_response(reply)
            
            speakable = speakable_for_tts(reply)
            if not speakable:
                yield ERROR_TEXT
            else:
                yield speakable

        except asyncio.CancelledError:
            # e) If generator is cancelled, cancel the task and re-raise
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            raise

    def _limit_slots_in_response(self, text: str) -> str:
        """
        Limit slot listings in response to max 3 for voice.
        Finds numbered slot lists (1. X, 2. Y, etc.) and keeps only first 3.
        """
        import re
        
        # Pattern to match numbered slot lines: "1. 9:00 AM - 9:30 AM" or "1. 09:00 - 09:30"
        slot_pattern = re.compile(r'^(\d+)\.\s+.+?(?:AM|PM|:\d{2})', re.MULTILINE)
        
        lines = text.split('\n')
        slot_lines = []
        other_lines = []
        slot_count = 0
        
        for line in lines:
            match = slot_pattern.match(line.strip())
            if match:
                slot_num = int(match.group(1))
                if slot_count < 3:
                    # Keep first 3 slots, renumber if needed
                    new_line = re.sub(r'^\d+\.', f'{slot_count + 1}.', line.strip())
                    other_lines.append(new_line)
                    slot_count += 1
                # Skip slots beyond 3
            else:
                other_lines.append(line)
        
        # If we removed slots, add a note
        if slot_count > 0 and slot_count < len([l for l in lines if slot_pattern.match(l.strip())]):
            other_lines.append("(Additional slots available - ask for specific time)")
        
        return '\n'.join(other_lines)


# Stub LLM that should never be called (llm_node is overridden)
class _StubLLM(LLM):
    async def chat(self, *, chat_ctx: ChatContext, tools, conn_options, parallel_tool_calls: bool = True, tool_choice, extra_kwargs) -> AsyncIterable:
        raise AssertionError("StubLLM should never be called - llm_node is overridden")
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass


server = AgentServer()


def build_backend_client(cfg) -> BackendClient:
    """Build the worker's backend client from config, including the internal key."""
    return BackendClient(
        base_url=cfg.backend_base_url,
        timeout=cfg.backend_timeout_seconds,
        internal_api_key=cfg.internal_api_key,
    )


@server.rtc_session()
async def entrypoint(ctx: agents.JobContext):
    call_started_at = time.monotonic()
    session_closed = asyncio.Event()

    logger.info("worker internal key: %s", fingerprint(settings.internal_api_key))

    backend_client = build_backend_client(settings)

    session = AgentSession(
        stt=inference.STT(model=settings.stt_model, language=settings.stt_language),
        tts=inference.TTS(model=settings.tts_model, voice=settings.tts_voice),
        llm=_StubLLM(),
        user_away_timeout=settings.user_away_timeout,
        turn_handling=TurnHandlingOptions(
            turn_detection=inference.TurnDetector(),
            endpointing={
                "mode": "fixed",
                "min_delay": settings.endpointing_min_delay,
                "max_delay": settings.endpointing_max_delay,
            },
            # Speculative LLM calls would run extra booking turns on the backend and corrupt the state
            preemptive_generation={"enabled": False},
        ),
    )

    # Create agent with backend client
    agent = BookingVoiceAgent(backend_client)
    # Store session_id (room name) on agent for use in llm_node
    agent._session_id = ctx.room.name

    agent_state = "initializing"
    caller_state = "listening"
    last_agent_finished_at: float | None = None
    unanswered_nudges = 0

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
        logger.info("voice session closed room=%s", ctx.room.name)
        session_closed.set()

    try:
        await session.start(agent=agent, room=ctx.room)
        asyncio.create_task(backend_client.wake())
        logger.info("voice session started room=%s", ctx.room.name)
    except BaseException as exc:
        logger.exception("Session start failed")
        raise

    # Greeting: use session.say directly, NOT generate_reply
    # generate_reply would send the instruction text to the backend as if the caller said it
    await session.say(GREETING_TEXT, allow_interruptions=True)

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