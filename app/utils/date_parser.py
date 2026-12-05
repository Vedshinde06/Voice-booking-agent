"""
Date parsing utilities for the booking agent.

Provides a single deterministic helper for parsing dates from user messages.
No LLM calls and no third-party dependencies (stdlib only).
"""
from datetime import date, datetime, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo

import re

IST = ZoneInfo("Asia/Kolkata")

# Month name -> number (full and abbreviated forms).
MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

# Weekday name -> weekday() value (Monday=0 ... Sunday=6).
WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

# Ordinal suffixes to strip from day tokens (e.g. "3rd" -> "3").
ORDINAL_SUFFIXES = ("st", "nd", "rd", "th")


def _get_today_ist() -> date:
    """Get today's date in IST timezone."""
    return datetime.now(IST).date()


def _is_bare_number(text: str) -> bool:
    """Check if the text is just a bare number (e.g., '3', '6')."""
    return text.strip().isdigit()


def _strip_ordinal(token: str) -> str:
    """Strip an ordinal suffix from a day token (e.g. '3rd' -> '3')."""
    lowered = token.lower()
    for suffix in ORDINAL_SUFFIXES:
        if lowered.endswith(suffix) and len(lowered) > len(suffix):
            return token[: -len(suffix)]
    return token


def _next_weekday(today: date, target_weekday: int, next_week: bool) -> date:
    """Return the date of the next occurrence of a weekday.

    If next_week is True, always return a date strictly in the future
    (even if today is that weekday, return next week's).
    If next_week is False, return this week's occurrence (today if it matches).
    """
    today_weekday = today.weekday()  # Monday=0
    delta = (target_weekday - today_weekday) % 7
    if next_week and delta == 0:
        delta = 7
    return today + timedelta(days=delta)


def _parse_relative_date(text: str, today: date) -> Optional[date]:
    """Parse relative date expressions like 'tomorrow', 'next Monday', etc."""
    text_lower = text.lower().strip()

    if text_lower == "today":
        return today
    elif text_lower == "tomorrow":
        return today + timedelta(days=1)
    elif text_lower == "day after tomorrow":
        return today + timedelta(days=2)

    # Handle "next <weekday>" and "this <weekday>"
    for prefix in ("next ", "this "):
        if text_lower.startswith(prefix):
            weekday_str = text_lower[len(prefix):].strip()
            if weekday_str in WEEKDAYS:
                next_week = prefix == "next "
                return _next_weekday(today, WEEKDAYS[weekday_str], next_week)

    return None


def _parse_month_day(text: str, today: date) -> Optional[date]:
    """Parse a month + day expression, with an optional year.

    Examples: 'December 3', '3 Dec', '3 December', '3 Dec 2026',
    '3 december 2026', '3rd Dec'.

    With no year, uses the next upcoming occurrence (this year if not yet
    passed, otherwise next year).
    """
    tokens = [_strip_ordinal(t).lower().strip(".,") for t in text.split() if t]
    if len(tokens) not in (2, 3):
        return None

    year = None
    if len(tokens) == 3:
        if not tokens[2].isdigit():
            return None
        year = int(tokens[2])
        tokens = tokens[:2]

    t0, t1 = tokens
    month = None
    day = None
    if t0 in MONTHS and t1.isdigit():
        month = MONTHS[t0]
        day = int(t1)
    elif t1 in MONTHS and t0.isdigit():
        month = MONTHS[t1]
        day = int(t0)
    else:
        return None

    if not (1 <= day <= 31):
        return None

    # Candidate years: the given year (if any), otherwise this year and
    # next year. Pick the next upcoming occurrence that is >= today.
    candidate_years = [year] if year else (today.year, today.year + 1)
    candidates = []
    for y in candidate_years:
        try:
            candidates.append(date(y, month, day))
        except ValueError:
            continue  # e.g. Feb 29 on a non-leap year

    future = [d for d in candidates if d >= today]
    if not future:
        return None
    return min(future)


def _parse_numeric(text: str, today: date) -> Optional[date]:
    """Parse numeric formats: YYYY-MM-DD and DD/MM/YYYY."""
    text = text.strip()

    # ISO format: YYYY-MM-DD
    parts = text.split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        y, m, d = (int(p) for p in parts)
        try:
            return date(y, m, d)
        except ValueError:
            return None

    # DD/MM/YYYY
    parts = text.split("/")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        d, m, y = (int(p) for p in parts)
        try:
            return date(y, m, d)
        except ValueError:
            return None

    return None


_MONTH_NAMES = "|".join(sorted(MONTHS.keys(), key=len, reverse=True))
_WEEKDAY_NAMES = "|".join(WEEKDAYS.keys())

# Regexes for spotting a date embedded inside a longer sentence.
_DATE_PATTERNS = [
    re.compile(rf"\b({_MONTH_NAMES})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+(\d{{4}}))?\b", re.IGNORECASE),  # Month Day [Year]
    re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_NAMES})(?:\s+(\d{{4}}))?\b", re.IGNORECASE),  # Day Month [Year]
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),  # YYYY-MM-DD
    re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"),  # DD/MM/YYYY
    re.compile(rf"\b(?:next|this)\s+({_WEEKDAY_NAMES})\b", re.IGNORECASE),  # next Monday / this Friday
    re.compile(r"\b(?:tomorrow|day after tomorrow)\b", re.IGNORECASE),
]


def _parse_single(text: str, today: date) -> Optional[date]:
    """Parse a single date string (exact match, no sentence extraction).

    This is the core parsing logic; `parse_date` wraps it with bare-number
    rejection and sentence-level date extraction.
    """
    text_stripped = text.strip()

    # 1. Relative dates
    relative_date = _parse_relative_date(text_stripped, today)
    if relative_date:
        return relative_date

    # 2. Numeric formats (ISO and DD/MM/YYYY)
    numeric_date = _parse_numeric(text_stripped, today)
    if numeric_date:
        return numeric_date

    # 3. Month + day expressions (with optional year)
    month_day_date = _parse_month_day(text_stripped, today)
    if month_day_date:
        return month_day_date

    return None


def _date_candidates(text: str) -> List[str]:
    """Return date-like substrings found in `text`, in order of appearance."""
    found: List[tuple[int, str]] = []
    for pattern in _DATE_PATTERNS:
        for m in pattern.finditer(text):
            found.append((m.start(), m.group(0)))
    # Sort by position, dedupe identical substrings keeping first occurrence.
    found.sort(key=lambda x: x[0])
    candidates: List[str] = []
    seen = set()
    for _, cand in found:
        if cand not in seen:
            seen.add(cand)
            candidates.append(cand)
    return candidates


def parse_date(text: str, today_ist: Optional[date] = None) -> Optional[date]:
    """
    Parse a date from user input text.

    Args:
        text: User's message text
        today_ist: Today's date in IST (defaults to current date in IST)

    Returns:
        Parsed date if successful, None if unparseable or a bare number

    Accepted formats:
        - 2026-12-03 (ISO)
        - 03/12/2026 (DD/MM/YYYY)
        - "3 dec 2026", "3 december 2026", "December 3", "3rd Dec"
        - "tomorrow", "day after tomorrow"
        - "next Monday", "this Friday"
        - With no year, uses the next upcoming occurrence
        - A date embedded anywhere in a longer sentence, e.g. "book on 3 Dec 2026"
    """
    import re

    if today_ist is None:
        today_ist = _get_today_ist()

    # Reject bare numbers (they're doctor/slot choices, not dates)
    if _is_bare_number(text):
        return None

    text_stripped = text.strip()

    # 1. Try the whole message as a single date expression.
    single = _parse_single(text_stripped, today_ist)
    if single:
        return single

    # 2. Otherwise, look for a date embedded in the sentence.
    for candidate in _date_candidates(text_stripped):
        parsed = _parse_single(candidate, today_ist)
        if parsed:
            return parsed

    return None


def is_past_date(parsed_date: date, today_ist: Optional[date] = None) -> bool:
    """Check if a parsed date is in the past relative to IST today."""
    if today_ist is None:
        today_ist = _get_today_ist()
    return parsed_date < today_ist


def format_date_for_display(parsed_date: date) -> str:
    """Format a date for display (YYYY-MM-DD)."""
    return parsed_date.isoformat()


def format_date_for_user(parsed_date: date) -> str:
    """Format a date for user-friendly display (e.g., '3 Dec 2026')."""
    return parsed_date.strftime("%d %b %Y")
