"""Text processing for TTS: sanitization and speakable conversion."""

import re
import unicodedata
from datetime import datetime


# Module-level regex constants (copied from v1_reference/main.py)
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


# --- to_speakable: converts dates/times to speakable format ---

_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]

_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_TIME_RANGE_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})\b(?:\s*IST)?", re.IGNORECASE)
# Match 24-hour time (HH:MM) but NOT if already followed by AM/PM
_SINGLE_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b(?!\s*(?:AM|PM)\b)(?!\s*:)")


def _format_date(match: re.Match) -> str:
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        dt = datetime(year, month, day)
        weekday = dt.strftime("%A")
        day_no_zero = str(dt.day)  # no leading zero
        month_name = _MONTHS[dt.month - 1]
        return f"{weekday}, {day_no_zero} {month_name} {year}"
    except ValueError:
        return match.group(0)  # return original if invalid date


def _format_time_12h(hour: int, minute: int) -> str:
    """Convert 24-hour to 12-hour format without leading zero."""
    if hour == 0:
        return f"12:{minute:02d} AM"
    elif hour < 12:
        return f"{hour}:{minute:02d} AM"
    elif hour == 12:
        return f"12:{minute:02d} PM"
    else:
        return f"{hour - 12}:{minute:02d} PM"


def _format_time_range(match: re.Match) -> str:
    h1, m1, h2, m2 = int(match.group(1)), int(match.group(2)), int(match.group(3)), int(match.group(4))
    start = _format_time_12h(h1, m1)
    end = _format_time_12h(h2, m2)
    return f"{start} to {end}"


def _format_single_time(match: re.Match) -> str:
    # Check if this is part of a time range (already handled)
    # We need to be careful not to double-process
    hour, minute = int(match.group(1)), int(match.group(2))
    return _format_time_12h(hour, minute)


def to_speakable(text: str) -> str:
    """
    Convert text to speakable format BEFORE sanitize_for_tts:
    a) YYYY-MM-DD -> "Thursday, 3 December 2026"
    b) HH:MM - HH:MM (or en dash) optionally followed by IST -> "10:30 AM to 11:00 AM"
    c) Single HH:MM (24-hour) -> "2:30 PM"
    d) Standalone "IST" token removed
    e) Touch nothing else (e.g., "10-digit" and "3 December" stay as they are)
    """
    # a) ISO date format
    text = _DATE_RE.sub(_format_date, text)

    # b) Time range (HH:MM - HH:MM or HH:MM–HH:MM) optionally followed by IST
    text = _TIME_RANGE_RE.sub(_format_time_range, text)

    # c) Single time HH:MM (24-hour) - but not if part of a range already handled
    # We use a negative lookahead/lookbehind to avoid matching times already converted
    # The _TIME_RANGE_RE already consumes the time ranges, so we just handle remaining standalone times
    text = _SINGLE_TIME_RE.sub(_format_single_time, text)

    # d) Remove standalone "IST" token
    text = re.sub(r"\bIST\b", "", text, flags=re.IGNORECASE)

    # Clean up any double spaces left by IST removal and strip trailing spaces
    text = re.sub(r"\s{2,}", " ", text)
    text = text.strip()

    return text


def speakable_for_tts(text: str) -> str:
    """Apply to_speakable then sanitize_for_tts."""
    return sanitize_for_tts(to_speakable(text))