"""Resolve the user's doctor choice in code.

Pure functions, no I/O. ``ordered_providers`` is the one place that decides the
order doctors are shown in: the system prompt block, the spoken fallback, the
list_providers tool and ``resolve_provider`` all use it, so "the second one"
always means the second doctor the user heard or saw, never raw id 2.
"""
from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Sequence
from typing import Any

# One table: specialty key -> words/phrases a user may say for it. A provider
# belongs to a key when one of the key's words appears in its specialization.
SPECIALTY_SYNONYMS: dict[str, tuple[str, ...]] = {
    "skin": (
        "skin", "skin care", "skincare", "skin doctor", "skin specialist",
        "dermatology", "dermatologist", "derma",
    ),
    "dental": (
        "dental", "dentist", "dentists", "dentistry", "teeth", "tooth",
    ),
    "physiotherapy": (
        "physio", "physiotherapy", "physiotherapist", "physiotherapists",
        "bones", "bone",
    ),
}

_ORDINAL_WORDS: dict[str, int] = {
    "first": 1, "1st": 1,
    "second": 2, "2nd": 2,
    "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5,
    "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7,
    "eighth": 8, "8th": 8,
    "ninth": 9, "9th": 9,
    "tenth": 10, "10th": 10,
}
_NUMBER_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_LAST_WORDS = ("last", "final")

# "number 2", "option two", "no 3", "#2"
_NUMBERED_RE = re.compile(
    r"(?:\b(?:number|no|option|choice)\s+|#\s*)(\d{1,2}|"
    + "|".join(_NUMBER_WORDS)
    + r")\b"
)

# Fuzzy name matching: a conservative cutoff, tokens of at least 4 letters
# (shorter tokens must match exactly), and the first letter must agree.
NAME_MATCH_CUTOFF = 0.8
_MIN_FUZZY_LEN = 4

_NON_WORD_RE = re.compile(r"[^\w\s#]|_")
_SPACE_RE = re.compile(r"\s+")
_HONORIFICS = {"dr", "doctor", "doc"}


def _get(provider: Any, key: str, default: Any = None) -> Any:
    if isinstance(provider, dict):
        return provider.get(key, default)
    return getattr(provider, key, default)


def ordered_providers(providers: Iterable[Any]) -> list[Any]:
    """Return the bookable, active providers in display order (by id).

    Drops providers marked inactive and providers without a service (they
    cannot be booked and are not shown). Position in this list, not the id,
    is what "first", "second" and "last" refer to.
    """
    kept = [
        p
        for p in providers
        if _get(p, "is_active", True) is not False
        and _get(p, "service_id") is not None
    ]
    return sorted(kept, key=lambda p: _get(p, "id"))


def _normalise(text: str) -> str:
    text = (text or "").casefold().replace("’", "'")
    text = re.sub(r"'s\b", "", text)  # "Neha's" -> "neha"
    text = _NON_WORD_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", text).strip()


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _name_parts(provider: Any) -> list[str]:
    return [t for t in _normalise(_get(provider, "name", "")).split() if t not in _HONORIFICS]


def _token_matches(token: str, part: str) -> bool:
    if token == part:
        return True
    if len(token) < _MIN_FUZZY_LEN or len(part) < _MIN_FUZZY_LEN:
        return False
    if token[0] != part[0]:
        return False
    return difflib.SequenceMatcher(None, token, part).ratio() >= NAME_MATCH_CUTOFF


def _match_by_name(text: str, providers: Sequence[Any]) -> list[Any]:
    """Providers matching the most name parts ("Kiran Rao" beats "Asha Rao")."""
    tokens = [t for t in text.split() if t not in _HONORIFICS]
    scored = []
    for p in providers:
        hits = sum(
            1 for part in _name_parts(p) if any(_token_matches(tok, part) for tok in tokens)
        )
        if hits:
            scored.append((hits, p))
    if not scored:
        return []
    best = max(hits for hits, _ in scored)
    return [p for hits, p in scored if hits == best]


def _specialty_keys(text: str) -> set[str]:
    return {
        key
        for key, phrases in SPECIALTY_SYNONYMS.items()
        if any(_has_phrase(text, ph) for ph in phrases)
    }


def _match_by_specialty(text: str, providers: Sequence[Any]) -> list[Any]:
    keys = _specialty_keys(text)
    if not keys:
        return []
    matched = []
    for p in providers:
        spec = _normalise(f"{_get(p, 'specialization', '')} {_get(p, 'service_name', '')}")
        if _specialty_keys(spec) & keys:
            matched.append(p)
    return matched


def _ordinal_positions(text: str, count: int) -> set[int]:
    """1-based positions the text refers to (may be several, or none)."""
    positions: set[int] = set()
    for word, pos in _ORDINAL_WORDS.items():
        if _has_phrase(text, word):
            positions.add(pos)
    if any(_has_phrase(text, w) for w in _LAST_WORDS):
        positions.add(count)
    for m in _NUMBERED_RE.finditer(text):
        raw = m.group(1)
        positions.add(int(raw) if raw.isdigit() else _NUMBER_WORDS[raw])
    # A bare number as the whole message ("2", "two") is a choice too.
    if text.isdigit() and len(text) <= 2:
        positions.add(int(text))
    elif text in _NUMBER_WORDS:
        positions.add(_NUMBER_WORDS[text])
    return positions


def resolve_provider(user_text: str, providers: Sequence[Any]) -> Any | None:
    """Return the one provider the user chose, or None.

    ``providers`` must already be in display order (see ``ordered_providers``).
    Tries name, then specialty/synonym, then ordinal. The first rule that
    matches anything decides: exactly one provider -> that provider; more
    than one -> None (ambiguous, never a guess). None when nothing matches.
    """
    text = _normalise(user_text)
    if not text or not providers:
        return None

    for matcher in (_match_by_name, _match_by_specialty):
        matched = matcher(text, providers)
        if matched:
            return matched[0] if len(matched) == 1 else None

    positions = _ordinal_positions(text, len(providers))
    if len(positions) == 1:
        pos = positions.pop()
        if 1 <= pos <= len(providers):
            return providers[pos - 1]
    return None


def describe_choice(provider: Any) -> str:
    """The one prompt line telling the model which provider the user chose."""
    return (
        f"The user chose provider_id={_get(provider, 'id')} "
        f"({_get(provider, 'name', '')}, {_get(provider, 'specialization', '')})."
    )
