import asyncio
import re

import pytest
from langchain_core.messages import AIMessageChunk

from voice_agent.main import SpeechOnlyGraph, sanitize_for_tts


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


class FakeLogger:
    def __init__(self):
        self.tts_text = []

    def record_tts_text(self, text):
        self.tts_text.append(text)

    def record_exception(self, _exception):
        pass

    def record_stream_ended(self, _ended_by):
        pass


class ChunkGraph:
    def __init__(self, chunks):
        self.chunks = chunks

    def astream(self, *args, **kwargs):
        async def stream():
            for chunk in self.chunks:
                yield AIMessageChunk(content=chunk)

        return stream()


def test_speech_graph_applies_langgraph_recursion_backstop():
    class ConfigGraph(ChunkGraph):
        def astream(self, *args, **kwargs):
            self.config = kwargs.get("config")
            return super().astream(*args, **kwargs)

    inner = ConfigGraph([])
    graph = SpeechOnlyGraph(inner, FakeLogger())

    async def collect():
        return [chunk async for chunk in graph.astream("input")]

    asyncio.run(collect())
    assert inner.config["recursion_limit"] == 32


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        (["This is safe.", " This is safe."], "This is safe."),
        (
            ["Reference BK-0123456789ABCDEF", "0123456789ABCDEF is ready."],
            "Reference is ready.",
        ),
    ],
)
def test_speech_graph_sanitizes_across_chunk_boundaries(chunks, expected):
    call_logger = FakeLogger()
    graph = SpeechOnlyGraph(ChunkGraph(chunks), call_logger)

    async def collect():
        return [chunk async for chunk in graph.astream()]

    emitted = asyncio.run(collect())
    # Chunks now end with a space for proper concatenation; use "".join and strip trailing
    concatenated = "".join(chunk.text for chunk in emitted).rstrip()
    assert concatenated == expected
    # call_logger records the safe_text (without our added trailing space in sanitize_for_tts)
    # but the stream wrapper adds a space; use rstrip for comparison
    assert " ".join(call_logger.tts_text).rstrip() == expected


# ===== SPACE-AFTER-PERIOD TEST (should pass after fix) =====

@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        # Pre-split sentence chunks
        (["Hello assistant. ", "How are you? ", "I can help."], "Hello assistant. How are you? I can help."),
        # Token-by-token chunks (no trailing sentence in this variant)
        (["Hello", " assistant", ".", " How", " are", " you", "?"], "Hello assistant. How are you?"),
    ],
)
def test_speech_graph_preserves_space_after_sentence_end(chunks, expected):
    """Ensure emitted chunks have a space after sentence-ending punctuation."""
    call_logger = FakeLogger()
    graph = SpeechOnlyGraph(ChunkGraph(chunks), call_logger)

    async def collect():
        return [chunk async for chunk in graph.astream()]

    emitted = asyncio.run(collect())
    concatenated = "".join(chunk.text for chunk in emitted).rstrip()
    # Should have single spaces, no missing space after punctuation
    assert concatenated == expected
    # Also verify call_logger recorded the same (strip trailing space for comparison)
    assert " ".join(call_logger.tts_text).rstrip() == expected


# ===== NEW TESTS FOR ENHANCED TTS SANITIZATION =====

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # 1. ASCII apostrophe normalization (smart quotes -> straight)
        ("I can\u2019t help with medical questions.", "I can't help with medical questions."),
        ("Willow Creek Clinic\u2019s assistant", "Willow Creek Clinic's assistant"),
        # 2. Curly double/single quotes normalized
        ('He said \u201cHello\u201d', 'He said "Hello"'),
        ('She said \u2018Hi\u2019', "She said 'Hi'"),
        # 3. Diacritics kept (letters with diacritics are L* category)
        ("Jos\u00e9 called", "Jos\u00e9 called"),
        # 4. "sorry" kept as a word (not in filler list)
        ("I'm sorry, that slot is taken.", "I'm sorry, that slot is taken."),
        # 5. Fillers: uh, um, hmm removed; sorry/oops/er/ah NOT removed
        ("uh, um, hmm so we can book", "so we can book"),
        ("er, ah, oops we go", "er, ah, oops we go"),  # er, ah, oops kept
        # 6. Collapse runs of 3+ identical words; 2-word runs kept
        ("We We We need a date", "We need a date"),
        ("He had had enough", "He had had enough"),  # only 2 "had" -> kept
        # 7. Em dash, en dash -> ", " or " - "; ellipsis -> space
        ("Hello\u2014world", "Hello, world"),
        ("Hello\u2013world", "Hello - world"),
        ("Hello\u2026world", "Hello world"),
        # 8. Symbols/emojis dropped
        ("Call me \u260e now", "Call me now"),
        ("Great! \U0001f600", "Great!"),
    ],
)
def test_sanitize_for_tts_new_requirements(raw, expected):
    assert sanitize_for_tts(raw) == expected
