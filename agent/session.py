"""The transport-agnostic session loop: event -> policy -> action."""
from __future__ import annotations

from dataclasses import dataclass, field

from .policy import Policy
from .types import ActionType, Event


@dataclass
class SessionResult:
    reached_human: bool
    steps: int
    log: list[dict] = field(default_factory=list)


class Session:
    def __init__(self, transport, policy: Policy, max_steps: int = 40) -> None:
        self.transport = transport
        self.policy = policy
        self.max_steps = max_steps
        self.history: list[Event] = []

    def run(self) -> SessionResult:
        log: list[dict] = []
        steps = 0
        for step in range(self.max_steps):
            event = self.transport.next_event()
            if event is None:
                break
            action = self.policy.decide(event, self.history)
            self.history.append(event)
            log.append(
                {
                    "step": step,
                    "event_type": event.type.value,
                    "event_text": event.text,
                    "action_type": action.type.value,
                    "action_value": action.value,
                    "reason": action.reason,
                }
            )
            self.transport.apply(action)
            steps = step + 1
            if action.type in (ActionType.HANDOFF, ActionType.END_CALL):
                break
        return SessionResult(
            reached_human=self.transport.reached_human,
            steps=steps,
            log=log,
        )
