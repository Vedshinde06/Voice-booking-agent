"""STT_EXTRA_KWARGS parsing, STT wiring and the per-turn latency log line."""

import logging
import sys

import pytest

sys.path.insert(0, 'F:\\Projects\\Booking_agent')

from livekit.agents.llm import ChatMessage

import voice.agent as agent_module
from voice.config import load_config, parse_stt_extra_kwargs

CONFIG_LOGGER = "voice.config"


def test_empty_or_missing_means_no_kwargs(caplog):
    caplog.set_level(logging.WARNING, logger=CONFIG_LOGGER)
    assert parse_stt_extra_kwargs(None) == {}
    assert parse_stt_extra_kwargs("") == {}
    assert parse_stt_extra_kwargs("   ") == {}
    assert caplog.records == []


def test_valid_json_is_applied(monkeypatch):
    monkeypatch.setenv(
        "STT_EXTRA_KWARGS",
        '{"utterance_end": true, "endpointing": 25, "eot_threshold": 0.8}',
    )
    cfg = load_config()
    assert cfg.stt_extra_kwargs == {"utterance_end": True, "endpointing": 25, "eot_threshold": 0.8}


def test_valid_kwargs_reach_inference_stt(monkeypatch):
    captured = {}

    class FakeSTT:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(agent_module.inference, "STT", FakeSTT)
    monkeypatch.setenv("STT_EXTRA_KWARGS", '{"numerals": true, "smart_format": false}')
    monkeypatch.setenv("STT_MODEL", "deepgram/nova-3")
    monkeypatch.setenv("STT_LANGUAGE", "en-IN")

    agent_module.build_stt(load_config())

    assert captured == {
        "model": "deepgram/nova-3",
        "language": "en-IN",
        "extra_kwargs": {"numerals": True, "smart_format": False},
    }


def test_invalid_json_falls_back_with_warning(caplog):
    caplog.set_level(logging.WARNING, logger=CONFIG_LOGGER)
    raw = '{"utterance_end": tru'
    assert parse_stt_extra_kwargs(raw) == {}
    assert len(caplog.records) == 1
    assert "not valid JSON" in caplog.records[0].getMessage()
    assert raw not in caplog.text


def test_non_object_json_falls_back(caplog):
    caplog.set_level(logging.WARNING, logger=CONFIG_LOGGER)
    assert parse_stt_extra_kwargs('[1, 2]') == {}
    assert "JSON object" in caplog.text


def test_unknown_keys_fall_back_and_warning_names_keys_only(caplog):
    caplog.set_level(logging.WARNING, logger=CONFIG_LOGGER)
    raw = '{"endpointing": 25, "api_key": "sk-SECRETVALUE", "zzz": 7}'
    assert parse_stt_extra_kwargs(raw) == {}
    message = caplog.records[0].getMessage()
    assert "api_key" in message and "zzz" in message
    assert "SECRETVALUE" not in caplog.text
    assert "25" not in message and "7" not in message


def test_non_scalar_value_falls_back_without_value(caplog):
    caplog.set_level(logging.WARNING, logger=CONFIG_LOGGER)
    assert parse_stt_extra_kwargs('{"endpointing": "PRIVATE-STRING"}') == {}
    assert "endpointing" in caplog.text
    assert "PRIVATE-STRING" not in caplog.text


def test_bad_env_does_not_crash_load_config(monkeypatch):
    monkeypatch.setenv("STT_EXTRA_KWARGS", "not json at all")
    assert load_config().stt_extra_kwargs == {}


def test_startup_line_lists_sorted_key_names(monkeypatch):
    monkeypatch.setenv("STT_EXTRA_KWARGS", '{"utterance_end": true, "endpointing": 25}')
    monkeypatch.setenv("STT_MODEL", "deepgram/nova-3")
    monkeypatch.setenv("STT_LANGUAGE", "en-IN")
    line = agent_module.stt_startup_line(load_config())
    assert line == "stt model=deepgram/nova-3 language=en-IN extra_kwargs_keys=['endpointing', 'utterance_end']"


def test_turn_line_has_delays_and_length_but_never_the_transcript():
    transcript = "My number is 9876543210, name Raju"
    item = ChatMessage(
        role="user",
        content=[transcript],
        metrics={"transcription_delay": 1.234, "end_of_turn_delay": 1.31},
    )
    line = agent_module.user_turn_metrics_line(item)
    assert line == (
        f"user turn transcription_delay=1.23 end_of_turn_delay=1.31 transcript_chars={len(transcript)}"
    )
    assert transcript not in line
    for word in ("Raju", "9876543210", "number"):
        assert word not in line


def test_turn_line_without_metrics_and_non_user_items():
    item = ChatMessage(role="user", content=["Yes."])
    assert agent_module.user_turn_metrics_line(item) == (
        "user turn transcription_delay=n/a end_of_turn_delay=n/a transcript_chars=4"
    )
    assistant = ChatMessage(role="assistant", content=["Booked."])
    assert agent_module.user_turn_metrics_line(assistant) is None
