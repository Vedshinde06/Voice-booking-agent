"""
Phone digit extraction in code, so the model never decides what digits the
caller said.

extract_digits(text) -> str
    Every phone digit found in the text, in order. Handles plain digits with
    spaces, dashes or commas, spoken digit words (zero/oh/o, one ... nine),
    "double nine" -> 99 and "triple five" -> 555. Other words are ignored.
    A leading +91 / 91 / 0 is stripped only when what is left is exactly
    10 digits. Numbers followed by am/pm, o'clock or an ordinal suffix
    ("2 PM", "15th") are times or dates, not phone digits.

normalize_phone(digits) -> (phone or None, count)
    phone only when there are exactly 10 digits. Never pads or cuts.
"""
from __future__ import annotations

import re

PHONE_LENGTH = 10

_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
# "oh" / "o" are also ordinary words ("Oh, my number is..."): they count as
# zero only next to another digit.
_AMBIGUOUS_ZERO = {"oh", "o"}
_MULTIPLIERS = {"double": 2, "triple": 3}
# A number followed by one of these is a time or a date, not phone digits.
_NOT_PHONE_SUFFIX = {"am", "pm", "oclock", "st", "nd", "rd", "th"}

_TOKEN_RE = re.compile(r"\d+|[a-z]+")


def _tokens(text: str) -> list[str]:
    lowered = (text or "").lower().replace("'", "").replace("’", "")
    return _TOKEN_RE.findall(lowered)


def _is_digit_token(tok: str) -> bool:
    return tok.isdigit() or tok in _DIGIT_WORDS


def _followed_by_time_or_ordinal(tokens: list[str], i: int) -> bool:
    nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
    if nxt in _NOT_PHONE_SUFFIX:
        return True
    # "2 p.m." tokenises as "2", "p", "m"
    after = tokens[i + 2] if i + 2 < len(tokens) else ""
    return nxt in {"a", "p"} and after == "m"


def strip_prefix(digits: str) -> str:
    """Strip a leading 91 or 0 only when exactly 10 digits are then left."""
    if len(digits) == PHONE_LENGTH + 2 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == PHONE_LENGTH + 1 and digits.startswith("0"):
        return digits[1:]
    return digits


def extract_digits(text: str) -> str:
    """Return the phone digits found in text (see module docstring)."""
    tokens = _tokens(text)
    # "oh"/"o" counts as zero only inside a run of digit tokens (multipliers
    # included) that also holds a real digit: "nine oh one", "oh oh seven".
    zero_ok = [False] * len(tokens)
    i = 0
    while i < len(tokens):
        j = i
        while j < len(tokens) and (_is_digit_token(tokens[j]) or tokens[j] in _MULTIPLIERS):
            j += 1
        if j > i and any(t not in _AMBIGUOUS_ZERO for t in tokens[i:j]):
            for k in range(i, j):
                zero_ok[k] = True
        i = max(j, i + 1)

    out: list[str] = []
    multiplier = 1
    for i, tok in enumerate(tokens):
        if tok in _MULTIPLIERS:
            multiplier = _MULTIPLIERS[tok]
            continue
        if not _is_digit_token(tok):
            multiplier = 1
            continue
        if tok in _AMBIGUOUS_ZERO and not zero_ok[i]:
            continue
        if _followed_by_time_or_ordinal(tokens, i):
            multiplier = 1
            continue
        value = tok if tok.isdigit() else _DIGIT_WORDS[tok]
        if multiplier > 1 and len(value) == 1:
            value = value * multiplier
        out.append(value)
        multiplier = 1
    return strip_prefix("".join(out))


def normalize_phone(digits: str) -> tuple[str | None, int]:
    """Return (phone, count): phone only when there are exactly 10 digits."""
    only = re.sub(r"\D", "", digits or "")
    count = len(only)
    return (only if count == PHONE_LENGTH else None), count
