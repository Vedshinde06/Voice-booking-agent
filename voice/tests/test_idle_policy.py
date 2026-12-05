"""Tests for idle_policy.py (copied from v1_reference)."""

from idle_policy import IdlePolicy


def _decide(**overrides):
    values = {
        "now": 20.0,
        "call_started_at": 0.0,
        "last_agent_finished_at": 10.0,
        "agent_state": "listening",
        "caller_state": "away",
        "unanswered_nudges": 0,
        "user_away_timeout": 8.0,
        "idle_nudge_count": 2,
        "max_call_seconds": 600.0,
    }
    values.update(overrides)
    return IdlePolicy.decide(**values)


def test_nudges_after_timeout_when_both_sides_are_idle():
    assert _decide().action == "nudge"
    assert _decide(now=17.9).action == "nothing"


def test_unanswered_nudge_limit_produces_goodbye():
    assert _decide(unanswered_nudges=2).action == "goodbye"


def test_caller_speech_resets_nudge_counter():
    decision = _decide(caller_state="speaking", unanswered_nudges=1)
    assert decision.action == "nothing"
    assert decision.reset_nudges is True


def test_busy_agent_and_non_away_caller_do_not_get_nudged():
    assert _decide(agent_state="thinking").action == "nothing"
    assert _decide(agent_state="speaking").action == "nothing"
    assert _decide(caller_state="listening").action == "nothing"


def test_max_call_time_goodbye_waits_for_speech_to_finish():
    assert _decide(now=600.0, agent_state="idle").action == "goodbye"
    assert _decide(now=600.0, agent_state="speaking").action == "nothing"
    assert _decide(now=600.0, caller_state="speaking").action == "nothing"