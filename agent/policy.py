"""Decision policies: rule-based baseline and LLM-backed policy."""
from __future__ import annotations

from typing import Protocol, Sequence

from .types import Action, ActionType, Event, EventType

HUMAN_KEYWORDS = ("人工", "客服", "顾问", "operator", "agent", "representative")
VERIFICATION_KEYWORDS = ("身份证", "密码", "验证码", "卡号", "cvv", "安全码")
VERIFICATION_PREFIXES = ("请输入", "请提供", "输入您的", "输入您")


class Policy(Protocol):
    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        ...


def is_verification_prompt(event: Event) -> bool:
    if event.type is not EventType.PROMPT:
        return False
    if event.meta.get("verification"):
        return True
    text = event.text
    return any(keyword in text for keyword in VERIFICATION_KEYWORDS) and any(
        prefix in text for prefix in VERIFICATION_PREFIXES
    )


def deterministic_action(event: Event) -> Action | None:
    """Rules that never need an LLM."""
    if event.type is EventType.HUMAN:
        return Action(ActionType.HANDOFF, reason="human picked up")
    if is_verification_prompt(event):
        return Action(ActionType.HANDOFF, reason="identity verification required")
    if event.type is EventType.USER_TAKEOVER:
        return Action(ActionType.END_CALL, reason="user took over")
    if event.type is EventType.CALL_ENDED:
        return Action(ActionType.END_CALL, reason="call ended")
    if event.type in (
        EventType.CALL_CONNECTED,
        EventType.HOLD_MUSIC,
        EventType.RINGBACK,
        EventType.QUEUE,
    ):
        return Action(ActionType.WAIT, reason=event.type.value)
    return None


class RuleBasedPolicy:
    """Offline baseline. The LLM policy falls back to it on any failure."""

    def __init__(self, goal: str = "转人工", max_repeats: int = 2) -> None:
        self.goal = goal
        self.max_repeats = max_repeats
        self._last_prompt = ""
        self._repeat_count = 0

    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        action = deterministic_action(event)
        if action is not None:
            return action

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


class LLMPolicy:
    """Ask an LLM for a structured action on menu prompts.

    Non-menu events stay deterministic (wait / handoff / end), so the LLM is
    only billed when there is an actual menu to reason about. Any exception
    falls back to :class:`RuleBasedPolicy`.
    """

    def __init__(
        self,
        client,
        goal: str = "转人工",
        fallback: RuleBasedPolicy | None = None,
        history_limit: int = 6,
        max_repeats: int = 3,
    ) -> None:
        self.client = client
        self.goal = goal
        self.fallback = fallback or RuleBasedPolicy(goal=goal)
        self.history_limit = history_limit
        self.max_repeats = max_repeats
        self._last_prompt = ""
        self._repeat_count = 0

    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        action = deterministic_action(event)
        if action is not None:
            return action

        if event.text == self._last_prompt:
            self._repeat_count += 1
        else:
            self._last_prompt = event.text
            self._repeat_count = 0
        if self._repeat_count >= self.max_repeats:
            return Action(ActionType.REQUEST_HUMAN, reason="menu repeated")

        try:
            action = self.client.decide(self.goal, event, history[-self.history_limit :])
        except Exception:
            return self.fallback.decide(event, history)
        return self._validate_llm_action(action, event, history)

    def _validate_llm_action(
        self, action: Action, event: Event, history: Sequence[Event]
    ) -> Action:
        """Reject hallucinated digits and map spoken selections back to keys."""
        options = event.meta.get("options", [])
        if not options:
            return action
        digits = {str(option.get("digit")) for option in options}
        if action.type is ActionType.DTMF:
            if action.value in digits:
                return action
            return self.fallback.decide(event, history)
        if action.type is ActionType.SPEAK and not event.meta.get("voice"):
            for option in options:
                label = str(option.get("label", ""))
                if action.value and (action.value in label or label in action.value):
                    return Action(
                        ActionType.DTMF,
                        value=str(option["digit"]),
                        reason=f"llm speak mapped to option: {label}",
                    )
            return self.fallback.decide(event, history)
        return action
