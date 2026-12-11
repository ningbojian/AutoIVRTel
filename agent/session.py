"""The transport-agnostic session loop: event -> policy -> action."""
from __future__ import annotations

from dataclasses import dataclass, field

from .policy import Policy
from .types import Action, ActionType, CallGoal, Event, EventType, GoalKind


@dataclass
class SessionResult:
    reached_human: bool
    steps: int
    log: list[dict] = field(default_factory=list)
    outcome: str = "unknown"
    elapsed_s: float = 0.0
    summary: str = ""
    goal_reached: bool = False
    result_text: str = ""
    goal: str = "转人工"


class Session:
    """Runs a policy against a transport (simulator) or one event at a time.

    ``transport`` is optional so the HTTP bridge can feed events from a real
    Android executor and reuse the exact same policy/logging code.
    """

    def __init__(
        self,
        transport=None,
        policy: Policy | None = None,
        max_steps: int = 40,
        goal: CallGoal | str | None = None,
    ) -> None:
        self.transport = transport
        self.policy = policy
        self.max_steps = max_steps
        if isinstance(goal, CallGoal):
            self.goal = goal
        elif goal:
            self.goal = CallGoal.from_text(goal)
        else:
            self.goal = getattr(policy, "goal_spec", None) or CallGoal()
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
            if action.type in (
                ActionType.HANDOFF,
                ActionType.REPORT,
                ActionType.END_CALL,
            ) or self.transport.done:
                break
        return self.result(steps)

    def result(self, steps: int | None = None) -> SessionResult:
        if steps is None:
            steps = len(self.log)
        reached_human = bool(getattr(self.transport, "reached_human", False)) or any(
            event.type is EventType.HUMAN for event in self.history
        )
        report = next(
            (
                record
                for record in reversed(self.log)
                if record["action_type"] == ActionType.REPORT.value
            ),
            None,
        )
        result_text = report["action_value"] if report else ""
        goal_reached = report is not None or (
            self.goal.kind is GoalKind.HANDOFF and reached_human
        )
        handoff_reason = next(
            (
                record["reason"]
                for record in reversed(self.log)
                if record["action_type"] == ActionType.HANDOFF.value
            ),
            "",
        )
        if report is not None:
            outcome = "goal_reached"
        elif reached_human:
            outcome = "human"
        elif "verification" in handoff_reason:
            outcome = "verification_handoff"
        elif any(record["action_type"] == ActionType.END_CALL.value for record in self.log):
            outcome = "ended"
        elif steps >= self.max_steps:
            outcome = "max_steps"
        else:
            outcome = "incomplete"
        elapsed_s = float(getattr(self.transport, "elapsed_s", 0.0))
        return SessionResult(
            reached_human=reached_human,
            steps=steps,
            log=list(self.log),
            outcome=outcome,
            elapsed_s=elapsed_s,
            summary=self._summary_text(outcome, steps, elapsed_s, result_text),
            goal_reached=goal_reached,
            result_text=result_text,
            goal=self.goal.description,
        )

    def progress(self) -> dict:
        """A UI-friendly snapshot of where the call is right now."""
        result = self.result()
        last_event = self.history[-1] if self.history else None
        last_record = self.log[-1] if self.log else None
        return {
            "step": len(self.log),
            "outcome": result.outcome,
            "summary": result.summary,
            "goal": self.goal.description,
            "goal_kind": self.goal.kind.value,
            "goal_reached": result.goal_reached,
            "result": result.result_text or None,
            "last_event": (
                {"type": last_event.type.value, "text": last_event.text}
                if last_event
                else None
            ),
            "last_action": (
                {
                    "type": last_record["action_type"],
                    "value": last_record["action_value"],
                    "reason": last_record["reason"],
                }
                if last_record
                else None
            ),
        }

    def _summary_text(
        self, outcome: str, steps: int, elapsed_s: float, result_text: str = ""
    ) -> str:
        suffix = f"（第 {steps} 步"
        if elapsed_s:
            suffix += f"，约 {elapsed_s:.0f} 秒"
        suffix += "）"

        if outcome == "goal_reached":
            detail = result_text[:80].strip()
            if detail and detail[-1] not in "。！？.!?":
                detail += "。"
            prefix = "：" if detail else ""
            return f"已完成「{self.goal.description}」{prefix}{detail}{suffix}"
        if outcome == "human":
            human_text = next(
                (
                    event.text
                    for event in reversed(self.history)
                    if event.type is EventType.HUMAN
                ),
                "",
            )
            detail = f"对方说：{human_text[:40]}。" if human_text else ""
            if self.goal.kind is GoalKind.QUERY:
                return (
                    f"已转接人工，尚未自动获取到「{self.goal.description}」结果，"
                    f"请接管并向客服说明。{detail}{suffix}"
                )
            return f"已到达真人客服，请接管。{detail}{suffix}"
        if outcome == "verification_handoff":
            return f"遇到身份核验，已停止自动操作，未输入任何信息，请接管。{suffix}"
        if outcome == "ended":
            return f"通话已结束。{suffix}"
        if outcome == "max_steps":
            return f"已达到步数上限，已停止自动操作。{suffix}"
        if not self.log:
            return "等待接通。"

        last = self.log[-1]
        action = last["action_type"]
        if action == "wait":
            if last["event_type"] == "queue":
                return f"正在排队：{last['event_text'][:40]}{suffix}"
            if last["event_type"] == "hold_music":
                if self.goal.kind is GoalKind.QUERY:
                    return f"正在等待「{self.goal.description}」查询结果{suffix}"
                return f"正在等待接通人工客服{suffix}"
            return f"正在等待{suffix}"
        if action == "dtmf":
            return f"正在按键导航（按 {last['action_value']}）{suffix}"
        if action == "speak":
            return f"正在语音导航（说“{last['action_value']}”）{suffix}"
        if action == "request_human":
            return f"正在请求转人工{suffix}"
        return f"进行中{suffix}"
