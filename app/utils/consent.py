"""
Consent utilities for explicit user affirmation checks.
"""
import re


def is_affirmation(text: str) -> bool:
    """
    Check if the user's message is a clear affirmation.

    Normalization:
    - Lowercase
    - Remove apostrophes
    - Strip all other punctuation
    - Collapse spaces

    Returns False if:
    - Text is empty
    - More than 8 words
    - Contains any negation/hesitation words

    Returns True only when an affirmative word/phrase is present and every
    remaining word is in the affirmative or filler set.
    """
    if not text or not text.strip():
        return False

    # Normalize: lowercase, remove apostrophes, strip punctuation, collapse spaces
    normalized = text.lower()
    normalized = normalized.replace("'", "")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    if not normalized:
        return False

    words = normalized.split()

    # More than 8 words -> False
    if len(words) > 8:
        return False

    negate = {
        "no", "not", "dont", "never", "cant", "wait", "hold", "stop", "cancel",
        "change", "different", "another", "actually", "but", "maybe", "later",
        "instead", "also", "however",
    }
    if any(word in negate for word in words):
        return False

    affirm = {
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed",
        "correct", "absolutely", "definitely", "alright", "proceed", "ahead",
    }
    filler = {
        "please", "thanks", "thank", "you", "the", "booking", "appointment", "it",
        "that", "this", "thats", "is", "are", "works", "work", "fine", "good",
        "great", "perfect", "sounds", "right", "go", "and", "book", "my", "me",
        "for", "to", "i", "would", "like", "want", "lets", "do", "so", "then",
        "now", "slot", "time", "visit",
    }

    has_affirm = any(word in affirm for word in words) or "book it" in normalized
    if not has_affirm:
        return False

    allowed = affirm | filler
    return all(word in allowed for word in words)