"""
Warm the chat model endpoint at the start of a voice call.

The free NVIDIA endpoint answers the first request after a long idle period in
about 7 s and later ones in about 1.3 s. One tiny request when the call starts
makes it warm by the caller's first sentence.

Logs only "warmup: ok latency_ms=N", "warmup: failed" or "warmup: skipped,
cooldown": never content, never PII. Never raises.
"""
import asyncio
import time
from typing import Optional

from langchain_core.messages import HumanMessage

from app.observability.logging_config import get_logger
from app.services.llm import client as llm_client_module

logger = get_logger(__name__)

WARMUP_COOLDOWN_SECONDS = 120.0
WARMUP_MAX_TOKENS = 4
WARMUP_PROMPT = "Hi"
# Upper bound for the one request; the client's own timeout normally ends it first
WARMUP_TIMEOUT_SECONDS = 30.0

# Monotonic time of the last accepted warmup (process-wide, in memory)
_last_warmup_at: Optional[float] = None


def claim_warmup_slot(now: Optional[float] = None) -> bool:
    """True if a warmup may run now (and starts the cooldown); False inside the cooldown.

    Synchronous check-and-set: no await in between, so concurrent requests on the
    event loop cannot both claim the slot.
    """
    global _last_warmup_at
    now = time.monotonic() if now is None else now
    if _last_warmup_at is not None and now - _last_warmup_at < WARMUP_COOLDOWN_SECONDS:
        logger.info("warmup: skipped, cooldown")
        return False
    _last_warmup_at = now
    return True


def reset_warmup_cooldown() -> None:
    """Forget the last warmup (tests)."""
    global _last_warmup_at
    _last_warmup_at = None


async def run_warmup() -> None:
    """One tiny request on the chat model client: same client, same thinking-off
    setting (carried by the client), no tools, small max_tokens. Never raises.

    Calls the underlying chat model directly, not LLMClient.ainvoke, so the
    wrapper's retry and provider fallback cannot turn it into more than one call.
    """
    start = time.monotonic()
    try:
        chat_model = llm_client_module.get_llm_client().client
        await asyncio.wait_for(
            chat_model.bind(max_tokens=WARMUP_MAX_TOKENS).ainvoke(
                [HumanMessage(content=WARMUP_PROMPT)]
            ),
            timeout=WARMUP_TIMEOUT_SECONDS,
        )
        logger.info("warmup: ok latency_ms=%d", int((time.monotonic() - start) * 1000))
    except Exception:  # noqa: BLE001 - a warmup must never surface an error
        logger.info("warmup: failed")
