"""
Consent utilities for explicit user affirmation checks.
"""
import re


def is_affirmation(text: str) -> bool:
    """
    Check if the user's message is a clear affirmation.

    Normalization:
    - Lowercase
    - Strip all punctuation
    - Collapse spaces

    Returns False if:
    - Text is empty
    - More than 6 words
    - Contains any negation/hesitation words

    Returns True only if EVERY remaining word belongs to the affirmative set.
    """
    if not text or not text.strip():
        return False

    # Normalize: lowercase, strip punctuation, collapse spaces
    normalized = text.lower()
    # Remove all punctuation
    normalized = re.sub(r'[^\w\s]', '', normalized)
    # Collapse whitespace
    normalized = re.sub(r'\s+', ' ', normalized).strip()

    if not normalized:
        return False

    words = normalized.split()

    # More than 6 words -> False
    if len(words) > 6:
        return False

    # Negation/hesitation words that make it False
    negative_words = {
        'no', 'not', 'dont', 'don', 'wait', 'change', 'different',
        'actually', 'another', 'but', 'maybe', 'later', 'stop', 'cancel'
    }

    # Check for negative words
    for word in words:
        if word in negative_words:
            return False

    # Affirmative words - ALL words must be in this set
    affirmative_words = {
        'yes', 'yeah', 'yep', 'yup', 'sure', 'correct', 'right',
        'confirm', 'confirmed', 'ok', 'okay', 'alright', 'perfect',
        'absolutely', 'definitely', 'please', 'go', 'ahead', 'book',
        'it', 'that', 'thats', 'is', 'sounds', 'good', 'do', 'thanks',
        'thank', 'you', 'and'
    }

    # Every word must be in the affirmative set
    for word in words:
        if word not in affirmative_words:
            return False

    return True