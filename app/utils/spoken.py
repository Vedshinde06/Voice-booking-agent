"""Spoken forms for fixed voice replies, and a check for times in the caller's words.

format_time_12h matches the voice worker's _format_time_12h (voice/speech_text.py)
exactly, so a fixed reply sounds the same as a model reply after the worker's
speech pass. The backend cannot import the worker package, hence the copy.
"""
import re
from datetime import date, timedelta

_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def format_time_12h(hour: int, minute: int) -> str:
    """24-hour to 12-hour, no leading zero: (9, 0) -> '9:00 AM', (14, 30) -> '2:30 PM'."""
    if hour == 0:
        return f"12:{minute:02d} AM"
    elif hour < 12:
        return f"{hour}:{minute:02d} AM"
    elif hour == 12:
        return f"12:{minute:02d} PM"
    else:
        return f"{hour - 12}:{minute:02d} PM"


def speak_hhmm(value: str) -> str | None:
    """'09:30' -> '9:30 AM'; None if not HH:MM."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value or "")
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        return None
    return format_time_12h(hour, minute)


def spoken_day(day: date, today: date) -> str:
    """'today', 'tomorrow', or the voice rules' date style: 'Thursday, 3 December'."""
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return f"{day.strftime('%A')}, {day.day} {_MONTHS[day.month - 1]}"


_NUMBER_WORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
)
_TIME_PATTERNS = [
    r"\d{1,2}\s*:\s*\d{2}",                              # 10:30
    r"\d{1,2}\s*(?:a\.?\s?m\.?|p\.?\s?m\.?)(?![a-z])",   # 9pm, 9 PM, 9 a.m.
    rf"\b(?:{_NUMBER_WORDS})\s+(?:a\.?\s?m\.?|p\.?\s?m\.?)(?![a-z])",  # nine pm
    rf"\b(?:{_NUMBER_WORDS})[\s-]+(?:o\s?clock|fifteen|thirty|forty[\s-]?five)\b",  # nine thirty
    r"\bo\s?clock\b",
    rf"\b(?:at|around|by|after|before|from|until|till)\s+(?:\d{{1,2}}|{_NUMBER_WORDS})\b",  # at 5
    r"\b(?:half|quarter)\s+(?:past|to)\b",
    r"\b(?:morning|afternoon|evening|night|tonight|noon|midday|lunch|lunchtime|"
    r"early|late|earliest|latest)\b",
]
_TIME_RE = re.compile("|".join(f"(?:{p})" for p in _TIME_PATTERNS), re.IGNORECASE)


def mentions_time(text: str) -> bool:
    """True if the caller names a time or time of day ('9 PM', 'nine thirty',
    'at 5', "o'clock", 'morning', 'after lunch', ...). Errs towards True."""
    cleaned = (text or "").replace("'", "").replace("’", "")
    return _TIME_RE.search(cleaned) is not None
