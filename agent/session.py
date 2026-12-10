"""The transport-agnostic session loop: event -> policy -> action."""
from __future__ import annotations

from dataclasses import dataclass, field

from .policy import Policy
from .types import Action, ActionType, Event, EventType


@dataclass
class SessionResult:
    reached_human: bool
    steps: int
    log: list[dict] = field(default_factory=list)
    outcome: str = "unknown"
    elapsed_s: float = 0.0


class Session:
    """Runs a policy against a transport (simulator) or one event at a time.

    ``transport`` is optional so the HTTP bridge can feed events from a real
    Android executor and reuse the exact same policy/logging code.
    """

    def __init__(self, transport=None, policy: Policy | None = None, max_steps: int = 40) -> None:
        self.transport = transport
        self.policy = policy
        self.max_steps = max_steps
        self.history: list[Event] = []
        self.log: list[dict] = []

    def step(self, event: Event) -> Action:
        action = self.policy.decide(event, self.history)
        self.history.append(event)
        self.log.append(
            {
                "step": len(self.log),
                "event_type": event.type.value,
                "event_text": event.text,
                "action_type": action.type.value,
                "action_value": action.value,
                "reason": action.reason,
            }
        )
        return action

    def run(self) -> SessionResult:
        if self.transport is None:
            raise RuntimeError("run() requires a transport; use step() for bridge sessions")
        steps = 0
        for step in range(self.max_steps):
            event = self.transport.next_event()
            if event is None:
                break
            action = self.step(event)
            self.transport.apply(action)
            steps = step + 1
            if action.type in (ActionType.HANDOFF, ActionType.END_CALL) or self.transport.done:
                break
        return self.result(steps)

    def result(self, steps: int | None = None) -> SessionResult:
        if steps is None:
            steps = len(self.log)
        reached = bool(getattr(self.transport, "reached_human", False)) or any(
            event.type is EventType.HUMAN for event in self.history
        )
        handoff_reason = next(
            (
                record["reason"]
                for record in reversed(self.log)
                if record["action_type"] == ActionType.HANDOFF.value
            ),
            "",
        )
        if reached:
            outcome = "human"
        elif "verification" in handoff_reason:
            outcome = "verification_handoff"
        elif any(record["action_type"] == ActionType.END_CALL.value for record in self.log):
            outcome = "ended"
        elif steps >= self.max_steps:
            outcome = "max_steps"
        else:
            outcome = "incomplete"
        return SessionResult(
            reached_human=reached,
            steps=steps,
            log=list(self.log),
            outcome=outcome,
            elapsed_s=float(getattr(self.transport, "elapsed_s", 0.0)),
        )
