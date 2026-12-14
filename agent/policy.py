"""Decision policies: rule-based baseline and LLM-backed policy."""
from __future__ import annotations

from typing import Protocol, Sequence

from .text_understanding import extract_answer, is_wait_prompt
from .types import (
    HUMAN_KEYWORDS,
    Action,
    ActionType,
    CallGoal,
    Event,
    EventType,
    GoalKind,
)

VERIFICATION_KEYWORDS = ("身份证", "密码", "验证码", "卡号", "cvv", "安全码")
VERIFICATION_PREFIXES = ("请输入", "请提供", "输入您的", "输入您")
QUERY_HINTS = ("查询", "查", "业务", "账单", "明细", "余额", "流量", "套餐", "资费", "服务")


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


def goal_action(event: Event, goal: CallGoal) -> Action | None:
    """Stop and report when the IVR has delivered the requested information."""
    if goal.kind is not GoalKind.QUERY:
        return None
    if event.type is not EventType.PROMPT:
        return None
    if is_verification_prompt(event):
        return None
    answer = event.meta.get("answer")
    if not answer:
        answer = extract_answer(event.text, goal)
    if event.meta.get("goal_reached") or answer:
        text = str(answer or event.text).strip()
        return Action(
            ActionType.REPORT,
            value=text,
            reason=f"goal reached: {goal.description}",
        )
    return None


def deterministic_action(event: Event) -> Action | None:
    """Rules that never need an LLM."""
    if event.type is EventType.HUMAN:
        return Action(ActionType.HANDOFF, reason="human picked up")
    if is_verification_prompt(event):
        return Action(ActionType.HANDOFF, reason="identity verification required")
    if (
        event.type is EventType.PROMPT
        and not event.meta.get("options")
        and is_wait_prompt(event.text)
    ):
        return Action(ActionType.WAIT, reason="wait prompt")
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

    def __init__(
        self,
        goal: str = "转人工",
        max_repeats: int = 2,
        goal_kind: GoalKind | str | None = None,
    ) -> None:
        self.goal_spec = CallGoal.from_text(goal, goal_kind)
        self.goal = self.goal_spec.description
        self.max_repeats = max_repeats
        self._last_prompt = ""
        self._repeat_count = 0
        self.last_decision_source = ""

    def set_goal(self, goal: CallGoal) -> None:
        self.goal_spec = goal
        self.goal = goal.description
        self._last_prompt = ""
        self._repeat_count = 0

    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        action = goal_action(event, self.goal_spec)
        if action is not None:
            self.last_decision_source = "goal"
            return action
        action = deterministic_action(event)
        if action is not None:
            self.last_decision_source = "deterministic"
            return action

        if event.text == self._last_prompt:
            self._repeat_count += 1
        else:
            self._last_prompt = event.text
            self._repeat_count = 0

        if self._repeat_count >= self.max_repeats:
            self.last_decision_source = "repeat"
            return Action(ActionType.REQUEST_HUMAN, reason="menu repeated")

        if event.meta.get("voice"):
            self.last_decision_source = "rule"
            return Action(ActionType.SPEAK, value=self.goal, reason="voice menu")

        options = event.meta.get("options", [])
        best = self._best_option(options)
        if best is not None:
            self.last_decision_source = "rule"
            return Action(
                ActionType.DTMF,
                value=str(best["digit"]),
                reason=self._reason(best),
            )
        self.last_decision_source = "rule"
        return Action(ActionType.REQUEST_HUMAN, reason="no actionable option")

    def confident_menu_action(self, event: Event) -> Action | None:
        """Zero-latency fast path: only act when the menu clearly matches.

        Returns ``None`` when the menu is ambiguous or needs free-text/LLM
        reasoning, so callers can fall through to the LLM.
        """
        if event.type is not EventType.PROMPT:
            return None
        if event.meta.get("voice"):
            return None
        options = event.meta.get("options") or []
        if not options:
            return None
        if self.goal_spec.kind is GoalKind.HANDOFF:
            human = [option for option in options if self._is_human_option(option)]
            if human:
                chosen = human[0]
                return Action(
                    ActionType.DTMF,
                    value=str(chosen["digit"]),
                    reason=self._reason(chosen),
                )
            matches = [
                option for option in options if self._has_goal_keyword(option)
            ]
            if len(matches) == 1:
                chosen = matches[0]
                return Action(
                    ActionType.DTMF,
                    value=str(chosen["digit"]),
                    reason=self._reason(chosen),
                )
            return None
        matches = [
            option
            for option in options
            if not self._is_human_option(option) and self._has_goal_keyword(option)
        ]
        if len(matches) == 1:
            chosen = matches[0]
            return Action(
                ActionType.DTMF,
                value=str(chosen["digit"]),
                reason=self._reason(chosen),
            )
        return None

    def _is_human_option(self, option: dict) -> bool:
        label = str(option.get("label", "")).lower()
        return any(keyword in label for keyword in HUMAN_KEYWORDS)

    def _has_goal_keyword(self, option: dict) -> bool:
        label = str(option.get("label", "")).lower()
        return any(keyword.lower() in label for keyword in self.goal_spec.keywords)

    def _best_option(self, options: Sequence[dict]) -> dict | None:
        best: dict | None = None
        best_score = -1
        for option in options:
            label = str(option.get("label", "")).lower()
            score = self._score(label)
            if score > best_score:
                best = option
                best_score = score
        return best

    def _score(self, label: str) -> int:
        human = any(keyword in label for keyword in HUMAN_KEYWORDS)
        goal_match = any(
            keyword.lower() in label for keyword in self.goal_spec.keywords
        )
        if self.goal_spec.kind is GoalKind.HANDOFF:
            if human:
                return 3
            if goal_match:
                return 2
            return 1
        if goal_match:
            return 3
        if any(hint in label for hint in QUERY_HINTS):
            return 2
        if human:
            return 0
        return 1

    def _reason(self, option: dict) -> str:
        label = str(option.get("label", ""))
        lowered = label.lower()
        human = any(keyword in lowered for keyword in HUMAN_KEYWORDS)
        goal_match = any(
            keyword.lower() in lowered for keyword in self.goal_spec.keywords
        )
        if self.goal_spec.kind is GoalKind.QUERY and goal_match:
            return f"query option: {label}"
        if human:
            return f"human option: {label}"
        if goal_match:
            return f"goal option: {label}"
        return f"explore option: {label}"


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
        goal_kind: GoalKind | str | None = None,
        cache: dict | None = None,
    ) -> None:
        self.client = client
        self.goal_spec = CallGoal.from_text(goal, goal_kind)
        self.goal = self.goal_spec.description
        self.fallback = fallback or RuleBasedPolicy(
            goal=self.goal, goal_kind=self.goal_spec.kind
        )
        self.history_limit = history_limit
        self.max_repeats = max_repeats
        self.cache = cache if cache is not None else {}
        self.last_decision_source = ""
        self._last_prompt = ""
        self._repeat_count = 0

    def set_goal(self, goal: CallGoal) -> None:
        self.goal_spec = goal
        self.goal = goal.description
        setter = getattr(self.fallback, "set_goal", None)
        if callable(setter):
            setter(goal)
        self._last_prompt = ""
        self._repeat_count = 0

    def decide(self, event: Event, history: Sequence[Event]) -> Action:
        action = goal_action(event, self.goal_spec)
        if action is not None:
            self.last_decision_source = "goal"
            return action
        action = deterministic_action(event)
        if action is not None:
            self.last_decision_source = "deterministic"
            return action

        if event.text == self._last_prompt:
            self._repeat_count += 1
        else:
            self._last_prompt = event.text
            self._repeat_count = 0
        if self._repeat_count >= self.max_repeats:
            self.last_decision_source = "repeat"
            return Action(ActionType.REQUEST_HUMAN, reason="menu repeated")

        fast = self.fallback.confident_menu_action(event)
        if fast is not None:
            self.last_decision_source = "rule"
            return fast

        key = self._cache_key(event)
        if key is not None and key in self.cache:
            self.last_decision_source = "cache"
            return self.cache[key]

        try:
            action = self.client.decide(
                self.goal,
                event,
                history[-self.history_limit :],
                goal_kind=self.goal_spec.kind.value,
            )
        except Exception:
            return self._fallback_decide(event, history)
        self.last_decision_source = "llm"
        validated = self._validate_llm_action(action, event, history)
        if key is not None:
            self._remember(key, validated)
        return validated

    def _fallback_decide(
        self, event: Event, history: Sequence[Event]
    ) -> Action:
        self.last_decision_source = "fallback"
        return self.fallback.decide(event, history)

    def _cache_key(self, event: Event) -> tuple | None:
        if event.type is not EventType.PROMPT:
            return None
        options = event.meta.get("options") or []
        option_key = tuple(
            (str(option.get("digit", "")), str(option.get("label", "")))
            for option in options
        )
        return (
            self.goal_spec.kind.value,
            self.goal_spec.description,
            bool(event.meta.get("voice")),
            event.text,
            option_key,
        )

    def _remember(self, key: tuple, action: Action) -> None:
        if key not in self.cache and len(self.cache) >= self._CACHE_LIMIT:
            self.cache.pop(next(iter(self.cache)), None)
        self.cache[key] = action

    _CACHE_LIMIT = 256

    def _validate_llm_action(
        self, action: Action, event: Event, history: Sequence[Event]
    ) -> Action:
        """Reject hallucinated digits and map spoken selections back to keys."""
        if action.type in (
            ActionType.REPORT,
            ActionType.HANDOFF,
            ActionType.END_CALL,
        ):
            # Completion and safety actions are deterministic, not LLM choices.
            return self._fallback_decide(event, history)
        options = event.meta.get("options", [])
        if not options:
            return action
        if self.goal_spec.kind is GoalKind.QUERY and action.type in (
            ActionType.REQUEST_HUMAN,
            ActionType.HANDOFF,
        ):
            if any(
                not self._is_human_option(option)
                and self._matches_goal(option)
                for option in options
            ):
                # A self-service entry exists; do not abandon the query yet.
                return self._fallback_decide(event, history)
        digits = {str(option.get("digit")) for option in options}
        if action.type is ActionType.DTMF:
            if action.value not in digits:
                return self._fallback_decide(event, history)
            chosen = next(
                (
                    option
                    for option in options
                    if str(option.get("digit")) == action.value
                ),
                None,
            )
            if self.goal_spec.kind is GoalKind.QUERY:
                if self._is_human_option(chosen) and (
                    event.meta.get("voice")
                    or any(
                        not self._is_human_option(option)
                        and self._matches_goal(option)
                        for option in options
                    )
                ):
                    # Do not hand off before trying an available self-service entry.
                    return self._fallback_decide(event, history)
                if any(
                    not self._is_human_option(option)
                    and self._has_goal_keyword(option)
                    for option in options
                ) and not self._has_goal_keyword(chosen):
                    # A more specific query entry exists; let rules pick it.
                    return self._fallback_decide(event, history)
                if not self._matches_goal(chosen):
                    # No explicit query signal: use deterministic menu order
                    # instead of an LLM guess about unlabeled options.
                    return self._fallback_decide(event, history)
            elif (
                chosen is not None
                and not self._is_human_option(chosen)
                and any(self._is_human_option(option) for option in options)
                and not self._has_goal_keyword(chosen)
            ):
                # A direct human option exists and the chosen entry is unrelated;
                # do not let the LLM wander before a handoff.
                return self._fallback_decide(event, history)
            return action
        if action.type is ActionType.SPEAK and not event.meta.get("voice"):
            for option in options:
                label = str(option.get("label", ""))
                if action.value and (action.value in label or label in action.value):
                    return Action(
                        ActionType.DTMF,
                        value=str(option["digit"]),
                        reason=f"llm speak mapped to option: {label}",
                    )
            return self._fallback_decide(event, history)
        return action

    def _is_human_option(self, option: dict) -> bool:
        label = str(option.get("label", "")).lower()
        return any(keyword in label for keyword in HUMAN_KEYWORDS)

    def _matches_goal(self, option: dict) -> bool:
        label = str(option.get("label", "")).lower()
        return self._has_goal_keyword(option) or any(
            hint in label for hint in QUERY_HINTS
        )

    def _has_goal_keyword(self, option: dict) -> bool:
        label = str(option.get("label", "")).lower()
        return any(
            keyword.lower() in label for keyword in self.goal_spec.keywords
        )
