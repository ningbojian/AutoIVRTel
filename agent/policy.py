"""Decision policy: turn the latest event plus history into exactly one action."""
from __future__ import annotations

from typing import Protocol, Sequence

from .types import Action, ActionType, Event, EventType

HUMAN_KEYWORDS = ("人工", "客服", "顾问", "operator", "agent", "representative")


class Policy(Protocol):
    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        ...


class RuleBasedPolicy:
    """Offline placeholder for the LLM policy.

    It demonstrates the action space and the handoff rules. Replace it with an
    LLM-backed policy that returns structured output; the session loop does not
    need to change.
    """

    def __init__(self, goal: str = "转人工", max_repeats: int = 2) -> None:
        self.goal = goal
        self.max_repeats = max_repeats
        self._last_prompt = ""
        self._repeat_count = 0

    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        if event.type is EventType.HUMAN:
            return Action(ActionType.HANDOFF, reason="human picked up")
        if event.type is EventType.CALL_ENDED:
            return Action(ActionType.END_CALL, reason="call ended")
        if event.type in (EventType.HOLD_MUSIC, EventType.RINGBACK, EventType.QUEUE):
            return Action(ActionType.WAIT, reason=event.type.value)
        if event.type is not EventType.PROMPT:
            return Action(ActionType.WAIT, reason=event.type.value)

        if event.text == self._last_prompt:
            self._repeat_count += 1
        else:
            self._last_prompt = event.text
            self._repeat_count = 0

        if event.meta.get("voice"):
            return Action(ActionType.SPEAK, value=self.goal, reason="voice menu")

        options = event.meta.get("options", [])
        for option in options:
            label = str(option.get("label", ""))
            if any(keyword in label.lower() for keyword in HUMAN_KEYWORDS):
                return Action(
                    ActionType.DTMF,
                    value=str(option["digit"]),
                    reason=f"human option: {label}",
                )
        for option in options:
            label = str(option.get("label", ""))
            if self.goal and self.goal in label:
                return Action(
                    ActionType.DTMF,
                    value=str(option["digit"]),
                    reason=f"goal option: {label}",
                )
        if self._repeat_count >= self.max_repeats:
            return Action(ActionType.REQUEST_HUMAN, reason="menu repeated")
        if options:
            first = options[0]
            return Action(
                ActionType.DTMF,
                value=str(first["digit"]),
                reason=f"fallback option: {first.get('label', '')}",
            )
        return Action(ActionType.REQUEST_HUMAN, reason="no actionable option")
