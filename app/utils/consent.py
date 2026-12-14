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


_BARE_AFFIRM_WORDS = {"yes", "yeah", "yep", "yup"}


def is_bare_affirmation(text: str) -> bool:
    """True only for a plain yes: 'yes', 'yeah', 'yep', 'yup', 'yes please'.

    Every word must be one of those (plus 'please'); anything else
    ('yes, book another one', 'yes I want to change it', 'okay') is False.
    """
    if not text or not text.strip():
        return False
    normalized = text.lower().replace("'", "").replace("’", "")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    words = normalized.split()
    if not words or not any(w in _BARE_AFFIRM_WORDS for w in words):
        return False
    return all(w in _BARE_AFFIRM_WORDS or w == "please" for w in words)


_MODIFY_WORDS = {
    "change", "changing", "move", "moving", "reschedule", "rescheduling", "cancel",
    "cancelling", "canceling", "cancellation", "modify", "switch", "postpone",
}
_MODIFY_PHRASES = (
    "different time", "another time", "different day", "another day",
    "different date", "another date", "push it", "push back", "call it off",
)
# Explicitly asking for an additional booking: the model handles it.
_NEW_BOOKING_PHRASES = (
    "another appointment", "new appointment", "second appointment",
    "additional appointment", "one more appointment", "book another", "another booking",
    "new booking", "second booking", "book one more",
)


def is_modify_request(text: str) -> bool:
    """True if the caller asks to change, move, reschedule or cancel a booking.

    Same normalization as is_affirmation. False when the message also asks
    explicitly for another / a new appointment ("book another appointment at a
    different time"): when in doubt, the model answers.
    """
    if not text or not text.strip():
        return False
    normalized = text.lower().replace("'", "").replace("’", "")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return False
    padded = f" {normalized} "
    if any(f" {phrase} " in padded for phrase in _NEW_BOOKING_PHRASES):
        return False
    words = normalized.split()
    return any(w in _MODIFY_WORDS for w in words) or any(
        f" {phrase} " in padded for phrase in _MODIFY_PHRASES
    )


# Words that show the caller is (re)entering a booking flow.
_BOOKING_FLOW_WORDS = {
    "book", "booking", "appointment", "appointments", "slot", "slots", "doctor", "dr",
}


def mentions_booking(text: str) -> bool:
    """True if the caller's message is about booking or a doctor.

    Same normalization as is_modify_request. Used to mark that a new booking flow
    has started after a confirmed booking; a false positive only means a later
    bare "no" goes to the model instead of ending the call.
    """
    if not text or not text.strip():
        return False
    normalized = text.lower().replace("'", "").replace("’", "")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return False
    padded = f" {normalized} "
    if any(f" {phrase} " in padded for phrase in _NEW_BOOKING_PHRASES):
        return True
    return any(w in _BOOKING_FLOW_WORDS for w in normalized.split())


def is_closing_reply(text: str) -> bool:
    """
    Check if the caller's message only declines further help, thanks, or says goodbye.

    Used after "Is there anything else?" — e.g. "no", "no thanks", "that's all",
    "thank you", "bye". Uses the same normalization as is_affirmation.

    Returns True only when a closing word/phrase is present and every word is in
    the closing or filler set. Anything else ("no, actually book another",
    "yes", "can I change the time") returns False, so the conversation continues.
    """
    if not text or not text.strip():
        return False

    normalized = text.lower()
    normalized = normalized.replace("'", "").replace("’", "")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    if not normalized:
        return False

    words = normalized.split()
    if len(words) > 10:
        return False

    closing_words = {
        "no", "nope", "nah", "thanks", "thank", "thankyou", "bye", "goodbye",
        "byebye", "nothing", "cheers",
    }
    closing_phrases = (
        "thats all", "thats it", "im good", "im fine", "im done", "all good",
        "all set", "were done", "were good",
    )
    filler = {
        "you", "so", "much", "very", "that", "thats", "all", "it", "for", "now",
        "im", "i", "am", "good", "fine", "ok", "okay", "great", "have", "a",
        "nice", "day", "else", "everything", "will", "be", "please", "alright",
        "oh", "and", "set", "really", "appreciate", "is", "done", "were", "we",
        "today", "sir", "maam", "then", "awesome", "perfect", "lot", "take", "care",
    }

    padded = f" {normalized} "
    has_closing = any(word in closing_words for word in words) or any(
        f" {phrase} " in padded for phrase in closing_phrases
    )
    if not has_closing:
        return False

    allowed = closing_words | filler
    return all(word in allowed for word in words)