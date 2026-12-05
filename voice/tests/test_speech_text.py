"""Tests for speech_text.py: sanitize_for_tts, to_speakable, and speakable_for_tts."""

import pytest

from speech_text import sanitize_for_tts, to_speakable, speakable_for_tts


# --- Original V1 sanitize_for_tts tests (from test_tts_sanitizer.py) ---

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("**Hello** `there` #friend", "Hello there friend"),
        ("First line\n| slot | time |\n| --- | --- |\nLast line", "First line Last line"),
        ("Booking BK-0123456789ABCDEF0123456789ABCDEF is ready.", "Booking is ready."),
        ("Slot SL-0123456789ABCDEF01234567 is open.", "Slot is open."),
        ("Your time is 2027-01-04T21:00:00+00:00 UTC.", "Your time is ."),
        ("First sentence. First sentence.", "First sentence."),
    ],
)
def test_sanitize_for_tts_removes_unsafe_or_repeated_text(raw, expected):
    assert sanitize_for_tts(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Zero-width spaces
        ("Hello\u200bWorld", "HelloWorld"),
        ("Test\u200c\u200d\ufeff", "Test"),
        # Garbled punctuation
        ("Hello...... World", "Hello World"),
        ("Hello\u2026 \u2026 World", "Hello World"),
        ("Hello--- World", "Hello World"),
        ("Hello___ World", "Hello World"),
        ("Hello=== World", "Hello World"),
        ("Hello... World", "Hello World"),
        ("Hello\u2026 World", "Hello World"),
        # Repeated words: collapse runs of 3+ to single word; keep runs of 1-2
        ("We We We need to book", "We need to book"),
        ("The The The appointment", "The appointment"),
        ("Book an an appointment", "Book an an appointment"),  # 2-word run kept
        ("Hello hello world", "Hello hello world"),  # 2-word run kept
        # Filler words: only uh, um, hmm removed; er, ah, oops, sorry kept
        ("Uh, let me check", "let me check"),
        ("Um um, I think", "I think"),
        ("Er, wait a moment", "Er, wait a moment"),
        ("Ah ah, I see", "Ah ah, I see"),
        ("Hmm hmm, okay", "okay"),
        ("Oops oops, sorry", "Oops oops, sorry"),
        ("Sorry sorry, my mistake", "Sorry sorry, my mistake"),
    ],
)
def test_sanitize_for_tts_enhanced_cleaning(raw, expected):
    assert sanitize_for_tts(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected_contains"),
    [
        ("Book an appointment for Vedart...…… … … ...… … ...… ......… The ......We … ...… …… … ...Oops… … … … … …Book an appointment for Vedant", "Book an appointment for Vedant"),
        ("We We We We need to to to book a a a slot", "We need to book a slot"),
    ],
)
def test_sanitize_for_tts_complex_garbled_output(raw, expected_contains):
    result = sanitize_for_tts(raw)
    assert expected_contains in result


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # ASCII apostrophe normalization (smart quotes -> straight)
        ("I can\u2019t help with medical questions.", "I can't help with medical questions."),
        ("Willow Creek Clinic\u2019s assistant", "Willow Creek Clinic's assistant"),
        # Curly double/single quotes normalized
        ('He said \u201cHello\u201d', 'He said "Hello"'),
        ('She said \u2018Hi\u2019', "She said 'Hi'"),
        # Diacritics kept (letters with diacritics are L* category)
        ("Jos\u00e9 called", "Jos\u00e9 called"),
        # "sorry" kept as a word (not in filler list)
        ("I'm sorry, that slot is taken.", "I'm sorry, that slot is taken."),
        # Fillers: uh, um, hmm removed; sorry/oops/er/ah NOT removed
        ("uh, um, hmm so we can book", "so we can book"),
        ("er, ah, oops we go", "er, ah, oops we go"),  # er, ah, oops kept
        # Collapse runs of 3+ identical words; 2-word runs kept
        ("We We We need a date", "We need a date"),
        ("He had had enough", "He had had enough"),  # only 2 "had" -> kept
        # Em dash, en dash -> ", " or " - "; ellipsis -> space
        ("Hello\u2014world", "Hello, world"),
        ("Hello\u2013world", "Hello - world"),
        ("Hello\u2026world", "Hello world"),
        # Symbols/emojis dropped
        ("Call me \u260e now", "Call me now"),
        ("Great! \U0001f600", "Great!"),
    ],
)
def test_sanitize_for_tts_new_requirements(raw, expected):
    assert sanitize_for_tts(raw) == expected


# --- Tests for to_speakable ---

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # a) YYYY-MM-DD -> "Thursday, 3 December 2026"
        ("2026-12-03", "Thursday, 3 December 2026"),
        ("Your appointment is on 2026-12-03.", "Your appointment is on Thursday, 3 December 2026."),
        # b) Time range "HH:MM - HH:MM" or "HH:MM-HH:MM" optionally followed by "IST"
        ("09:00 - 09:30 IST", "9:00 AM to 9:30 AM"),
        ("13:30 - 14:00", "1:30 PM to 2:00 PM"),
        ("10:00–11:00", "10:00 AM to 11:00 AM"),  # en dash
        ("09:00-09:30", "9:00 AM to 9:30 AM"),  # hyphen
        # c) Single "HH:MM" (24-hour) -> "2:30 PM"
        ("14:30", "2:30 PM"),
        ("09:00", "9:00 AM"),
        ("00:00", "12:00 AM"),
        ("12:00", "12:00 PM"),
        # d) Standalone "IST" removed
        ("The timezone is IST", "The timezone is"),
        ("IST", ""),
        # e) Touch nothing else
        ("Your 10-digit number", "Your 10-digit number"),
        ("3 December", "3 December"),
        ("Call at 10:30", "Call at 10:30 AM"),
    ],
)
def test_to_speakable(raw, expected):
    assert to_speakable(raw) == expected


# --- Tests for full pipeline: speakable_for_tts ---

@pytest.mark.parametrize(
    ("raw", "expected_not_contains"),
    [
        # Never returns ISO dates
        ("2026-12-03", "2026-12-03"),
        # Never returns "IST"
        ("09:00 - 09:30 IST", "IST"),
        # Never returns markdown characters
        ("**bold**", "*"),
        ("# header", "#"),
    ],
)
def test_speakable_for_tts_pipeline(raw, expected_not_contains):
    result = speakable_for_tts(raw)
    assert expected_not_contains not in result


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Full pipeline test
        ("Your appointment is on 2026-12-03 at 09:00 - 09:30 IST.", "Your appointment is on Thursday, 3 December 2026 at 9:00 AM to 9:30 AM."),
        ("The slot 13:30 - 14:00 is available.", "The slot 1:30 PM to 2:00 PM is available."),
        ("Call me at 14:30.", "Call me at 2:30 PM."),
        ("Your 10-digit number is 1234567890.", "Your 10-digit number is 1234567890."),
        ("The date is 3 December.", "The date is 3 December."),
    ],
)
def test_speakable_for_tts_full_pipeline(raw, expected):
    assert speakable_for_tts(raw) == expected