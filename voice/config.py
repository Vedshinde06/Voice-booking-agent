"""Configuration for the voice worker, loaded from environment variables."""

import json
import logging
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# STT_EXTRA_KWARGS keys that may be forwarded to inference.STT (nova-3 and Flux options)
ALLOWED_STT_EXTRA_KEYS = frozenset({
    "endpointing",
    "interim_results",
    "utterance_end",
    "smart_format",
    "numerals",
    "eot_threshold",
    "eager_eot_threshold",
    "eot_timeout_ms",
})


def parse_stt_extra_kwargs(raw: str | None) -> dict:
    """Parse STT_EXTRA_KWARGS (a JSON object). Any problem -> warning and {}.

    Warnings name keys only, never values. Values must be booleans or numbers.
    """
    if raw is None or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        logger.warning("STT_EXTRA_KWARGS is not valid JSON; using no STT extra kwargs")
        return {}
    if not isinstance(parsed, dict):
        logger.warning("STT_EXTRA_KWARGS must be a JSON object; using no STT extra kwargs")
        return {}
    unknown = sorted(k for k in parsed if k not in ALLOWED_STT_EXTRA_KEYS)
    if unknown:
        logger.warning(
            "STT_EXTRA_KWARGS has unsupported keys %s; using no STT extra kwargs", unknown
        )
        return {}
    bad_type = sorted(k for k, v in parsed.items() if not isinstance(v, (bool, int, float)))
    if bad_type:
        logger.warning(
            "STT_EXTRA_KWARGS keys %s must be booleans or numbers; using no STT extra kwargs",
            bad_type,
        )
        return {}
    return parsed


@dataclass(frozen=True)
class Config:
    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: str
    backend_base_url: str
    backend_timeout_seconds: float
    internal_api_key: str
    stt_model: str
    stt_language: str
    tts_model: str
    tts_voice: str
    endpointing_min_delay: float
    endpointing_max_delay: float
    user_away_timeout: float
    idle_nudge_count: int
    max_call_seconds: float
    filler_after_seconds: float
    stt_extra_kwargs: dict = field(default_factory=dict)


def load_config() -> Config:
    return Config(
        livekit_url=os.getenv("LIVEKIT_URL", ""),
        livekit_api_key=os.getenv("LIVEKIT_API_KEY", ""),
        livekit_api_secret=os.getenv("LIVEKIT_API_SECRET", ""),
        backend_base_url=os.getenv("BACKEND_BASE_URL", "http://localhost:8000"),
        backend_timeout_seconds=float(os.getenv("BACKEND_TIMEOUT_SECONDS", "45")),
        internal_api_key=os.getenv("INTERNAL_API_KEY", ""),
        stt_model=os.getenv("STT_MODEL", "deepgram/nova-3"),
        stt_language=os.getenv("STT_LANGUAGE", "en-IN"),
        tts_model=os.getenv("TTS_MODEL", "inworld/inworld-tts-2"),
        tts_voice=os.getenv("TTS_VOICE", "Ashley"),
        endpointing_min_delay=float(os.getenv("ENDPOINTING_MIN_DELAY", "0.5")),
        endpointing_max_delay=float(os.getenv("ENDPOINTING_MAX_DELAY", "2.0")),
        user_away_timeout=float(os.getenv("USER_AWAY_TIMEOUT", "8")),
        idle_nudge_count=int(os.getenv("IDLE_NUDGE_COUNT", "2")),
        max_call_seconds=float(os.getenv("MAX_CALL_SECONDS", "300")),
        filler_after_seconds=float(os.getenv("FILLER_AFTER_SECONDS", "2.0")),
        stt_extra_kwargs=parse_stt_extra_kwargs(os.getenv("STT_EXTRA_KWARGS")),
    )


settings = load_config()