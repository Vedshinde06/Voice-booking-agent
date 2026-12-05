"""Pure decisions for caller inactivity and maximum call duration."""

from dataclasses import dataclass
from typing import Literal

IdleAction = Literal["nothing", "nudge", "goodbye"]


@dataclass(frozen=True)
class IdleDecision:
    action: IdleAction
    reset_nudges: bool = False


class IdlePolicy:
    """Decide whether a silent or overlong call needs an automatic response."""

    @staticmethod
    def decide(
        *,
        now: float,
        call_started_at: float,
        last_agent_finished_at: float | None,
        agent_state: str,
        caller_state: str,
        unanswered_nudges: int,
        user_away_timeout: float,
        idle_nudge_count: int,
        max_call_seconds: float,
    ) -> IdleDecision:
        if now - call_started_at >= max_call_seconds:
            if caller_state == "speaking" or agent_state in {"speaking", "thinking"}:
                return IdleDecision("nothing", reset_nudges=caller_state == "speaking")
            return IdleDecision("goodbye")

        if caller_state == "speaking":
            return IdleDecision("nothing", reset_nudges=True)

        if (
            last_agent_finished_at is None
            or agent_state not in {"idle", "listening"}
            or caller_state != "away"
        ):
            return IdleDecision("nothing")

        if now - last_agent_finished_at < user_away_timeout:
            return IdleDecision("nothing")

        if unanswered_nudges >= idle_nudge_count:
            return IdleDecision("goodbye")

        return IdleDecision("nudge")
