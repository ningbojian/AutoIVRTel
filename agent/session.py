"""The transport-agnostic session loop: event -> policy -> action."""
from __future__ import annotations

from dataclasses import dataclass, field

from .policy import Policy
from .types import (
    Action,
    ActionType,
    CallGoal,
    Event,
    EventType,
    GoalKind,
    build_goals,
)


@dataclass
class GoalResult:
    description: str
    kind: GoalKind
    status: str = "pending"
    result: str = ""

    def as_dict(self) -> dict:
        return {
            "description": self.description,
            "kind": self.kind.value,
            "status": self.status,
            "result": self.result or None,
        }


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
    goals: list[dict] = field(default_factory=list)


class Session:
    """Runs a policy against a transport (simulator) or one event at a time.

    ``transport`` is optional so the HTTP bridge can feed events from a real
    Android executor and reuse the exact same policy/logging code.

    ``goal`` may be one goal or an ordered chain (``"查话费 → 转人工"``). A
    query result advances to the next goal instead of ending the call; the
    final handoff goal still ends automation.
    """

    def __init__(
        self,
        transport=None,
        policy: Policy | None = None,
        max_steps: int = 40,
        goal: CallGoal | str | list | tuple | None = None,
    ) -> None:
        self.transport = transport
        self.policy = policy
        self.max_steps = max_steps
        self.goals = self._normalize_goals(goal, policy)
        handoff_indexes = [
            index
            for index, item in enumerate(self.goals)
            if item.kind is GoalKind.HANDOFF
        ]
        if handoff_indexes and handoff_indexes != [len(self.goals) - 1]:
            raise ValueError("handoff goal must be last in a chain")
        self.active_index = 0
        self.goal = self.goals[0]
        self.goal_results = [
            GoalResult(goal.description, goal.kind) for goal in self.goals
        ]
        self.finished = False
        self.history: list[Event] = []
        self.log: list[dict] = []
        self._sync_policy_goal()

    @staticmethod
    def _normalize_goals(
        goal: CallGoal | str | list | tuple | None, policy: Policy | None
    ) -> list[CallGoal]:
        if goal is None:
            spec = getattr(policy, "goal_spec", None)
            return [spec or CallGoal()]
        if isinstance(goal, CallGoal):
            return [goal]
        if isinstance(goal, str):
            return build_goals(goal)
        goals: list[CallGoal] = []
        for item in goal:
            if isinstance(item, CallGoal):
                goals.append(item)
            else:
                goals.extend(build_goals(str(item)))
        return goals or [CallGoal()]

    def _sync_policy_goal(self) -> None:
        setter = getattr(self.policy, "set_goal", None)
        if callable(setter):
            setter(self.goal)

    def _record_action(self, action: Action) -> None:
        if action.type is ActionType.REPORT:
            status = "reached" if self.goal.kind is GoalKind.QUERY else "unresolved"
            self.goal_results[self.active_index].status = status
            self.goal_results[self.active_index].result = action.value
            self._advance()
        elif action.type is ActionType.HANDOFF:
            self._finish_on_handoff(action.reason)
        elif action.type is ActionType.END_CALL:
            self._mark_pending_unresolved()
            self.finished = True

    def _advance(self) -> None:
        if self.active_index + 1 < len(self.goals):
            self.active_index += 1
            self.goal = self.goals[self.active_index]
            self._sync_policy_goal()
        else:
            self.finished = True

    def _finish_on_handoff(self, reason: str = "") -> None:
        if "verification" in reason:
            # A safety handoff is not goal completion; nothing was entered and
            # the user must take over.
            self._mark_pending_unresolved()
            self.finished = True
            return
        if self.goal.kind is GoalKind.HANDOFF:
            self.goal_results[self.active_index].status = "reached"
        else:
            self.goal_results[self.active_index].status = "unresolved"
        # A human takeover satisfies the first later handoff goal in the chain.
        for index in range(self.active_index + 1, len(self.goals)):
            if (
                self.goals[index].kind is GoalKind.HANDOFF
                and self.goal_results[index].status == "pending"
            ):
                self.goal_results[index].status = "reached"
                self.active_index = index
                self.goal = self.goals[index]
                break
        for index in range(self.active_index + 1, len(self.goals)):
            if self.goal_results[index].status == "pending":
                self.goal_results[index].status = "unresolved"
        self.finished = True

    def _mark_pending_unresolved(self) -> None:
        for goal_result in self.goal_results:
            if goal_result.status == "pending":
                goal_result.status = "unresolved"

    def _reached_human(self) -> bool:
        return bool(getattr(self.transport, "reached_human", False)) or any(
            event.type is EventType.HUMAN for event in self.history
        )

    def step(self, event: Event) -> Action:
        action = self.policy.decide(event, self.history)
        self.history.append(event)
        self.log.append(
            {
                "step": len(self.log),
                "goal": self.goal.description,
                "event_type": event.type.value,
                "event_text": event.text,
                "action_type": action.type.value,
                "action_value": action.value,
                "reason": action.reason,
            }
        )
        self._record_action(action)
        return action

    def run(self) -> SessionResult:
        if self.transport is None:
            raise RuntimeError("run() requires a transport; use step() for bridge sessions")
        steps = 0
        for step in range(self.max_steps):
            if self.finished:
                break
            event = self.transport.next_event()
            if event is None:
                break
            action = self.step(event)
            self.transport.apply(action)
            steps = step + 1
            if self.finished or self.transport.done:
                break
        if not self.finished:
            self._mark_pending_unresolved()
            self.finished = True
        return self.result(steps)

    def result(self, steps: int | None = None) -> SessionResult:
        if steps is None:
            steps = len(self.log)
        reached_human = self._reached_human()
        goal_reached = all(
            goal_result.status == "reached" for goal_result in self.goal_results
        )
        statuses = [goal_result.status for goal_result in self.goal_results]
        any_reached = any(status == "reached" for status in statuses)
        pending = any(status == "pending" for status in statuses)
        result_text = "；".join(
            goal_result.result
            for goal_result in self.goal_results
            if goal_result.status == "reached" and goal_result.result
        )
        handoff_reason = next(
            (
                record["reason"]
                for record in reversed(self.log)
                if record["action_type"] == ActionType.HANDOFF.value
            ),
            "",
        )
        ended = any(
            record["action_type"] == ActionType.END_CALL.value for record in self.log
        )
        if goal_reached:
            if (
                len(self.goals) == 1
                and self.goals[0].kind is GoalKind.HANDOFF
                and reached_human
            ):
                outcome = "human"
            else:
                outcome = "goal_reached"
        elif pending:
            outcome = "incomplete"
        elif "verification" in handoff_reason:
            outcome = "verification_handoff"
        elif any_reached:
            outcome = "partial"
        elif reached_human:
            outcome = "human"
        elif ended:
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
            summary=self._summary_text(outcome, steps, elapsed_s),
            goal_reached=goal_reached,
            result_text=result_text,
            goal=" → ".join(goal.description for goal in self.goals),
            goals=[goal_result.as_dict() for goal_result in self.goal_results],
        )

    def progress(self) -> dict:
        """A UI-friendly snapshot of where the call is right now."""
        result = self.result()
        last_event = self.history[-1] if self.history else None
        last_record = self.log[-1] if self.log else None
        kinds = {goal.kind.value for goal in self.goals}
        return {
            "step": len(self.log),
            "outcome": result.outcome,
            "summary": result.summary,
            "goal": result.goal,
            "goal_kind": kinds.pop() if len(kinds) == 1 else "mixed",
            "active_goal": self.goal.description,
            "active_goal_kind": self.goal.kind.value,
            "goal_reached": result.goal_reached,
            "result": result.result_text or None,
            "goals": result.goals,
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

    def _summary_text(self, outcome: str, steps: int, elapsed_s: float) -> str:
        suffix = f"（第 {steps} 步"
        if elapsed_s:
            suffix += f"，约 {elapsed_s:.0f} 秒"
        suffix += "）"
        if not self.log:
            return "等待接通。"
        if len(self.goals) == 1:
            return self._single_summary(outcome, suffix)
        return self._chain_summary(outcome, suffix)

    def _single_summary(self, outcome: str, suffix: str) -> str:
        goal = self.goals[0]
        goal_result = self.goal_results[0]
        if outcome == "goal_reached":
            detail = goal_result.result[:80].strip()
            if detail and detail[-1] not in "。！？.!?":
                detail += "。"
            prefix = "：" if detail else ""
            return f"已完成「{goal.description}」{prefix}{detail}{suffix}"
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
            if goal.kind is GoalKind.QUERY:
                return (
                    f"已转接人工，尚未自动获取到「{goal.description}」结果，"
                    f"请接管并向客服说明。{detail}{suffix}"
                )
            return f"已到达真人客服，请接管。{detail}{suffix}"
        if outcome == "verification_handoff":
            return f"遇到身份核验，已停止自动操作，未输入任何信息，请接管。{suffix}"
        if outcome == "ended":
            return f"通话已结束。{suffix}"
        if outcome == "max_steps":
            return f"已达到步数上限，已停止自动操作。{suffix}"
        if outcome == "partial":
            return f"已完成部分目标，但未全部达成。{suffix}"
        return self._incomplete_text(suffix)

    def _chain_summary(self, outcome: str, suffix: str) -> str:
        completed = self._completed_prefix()
        unresolved = [
            self._unresolved_text(goal_result)
            for goal_result in self.goal_results
            if goal_result.status == "unresolved"
        ]
        if outcome == "goal_reached":
            parts = [
                self._reached_text(goal_result)
                for goal_result in self.goal_results
                if goal_result.status == "reached"
            ]
            return f"已完成全部目标：{'；'.join(parts)}。{suffix}"
        if outcome == "verification_handoff":
            prefix = f"{completed}；" if completed else ""
            return (
                f"{prefix}遇到身份核验，已停止自动操作，未输入任何信息，请接管。"
                f"{suffix}"
            )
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
            missing = "；".join(unresolved) or "部分目标未完成"
            return (
                f"已到达真人客服，但{missing}，请接管并向客服说明。{detail}{suffix}"
            )
        if outcome == "partial":
            reached_human = self._reached_human()
            completed = self._completed_prefix(exclude_handoff=reached_human)
            parts = [completed] if completed else []
            if unresolved:
                prefix = "但" if parts else ""
                parts.append(prefix + "；".join(unresolved))
            if reached_human:
                parts.append("已到达真人客服，请接管并向客服说明")
            elif any(
                record["action_type"] == ActionType.END_CALL.value
                for record in self.log
            ):
                parts.append("通话已结束")
            else:
                parts.append("已停止自动操作")
            return "；".join(parts) + f"。{suffix}"
        if outcome == "ended":
            prefix = f"{completed}；" if completed else ""
            return f"{prefix}通话已结束。{suffix}"
        if outcome == "max_steps":
            prefix = f"{completed}；" if completed else ""
            return f"{prefix}已达到步数上限，已停止自动操作。{suffix}"
        return self._incomplete_text(suffix, completed)

    def _reached_text(self, goal_result: GoalResult) -> str:
        if goal_result.kind is GoalKind.HANDOFF:
            return "已到达真人客服，请接管"
        detail = (goal_result.result or "").strip().rstrip("。！？.!?")
        if detail:
            return f"「{goal_result.description}」{detail}"
        return f"「{goal_result.description}」已完成"

    def _completed_prefix(self, exclude_handoff: bool = False) -> str:
        parts: list[str] = []
        for goal_result in self.goal_results:
            if goal_result.status != "reached":
                continue
            if goal_result.kind is GoalKind.HANDOFF:
                if not exclude_handoff:
                    parts.append("已到达真人客服")
                continue
            detail = (goal_result.result or "").strip().rstrip("。！？.!?")
            parts.append(
                f"已完成「{goal_result.description}」：{detail}"
                if detail
                else f"已完成「{goal_result.description}」"
            )
        return "；".join(parts)

    @staticmethod
    def _unresolved_text(goal_result: GoalResult) -> str:
        if goal_result.kind is GoalKind.QUERY:
            return f"「{goal_result.description}」未获取到结果"
        return f"「{goal_result.description}」没有完成"

    def _incomplete_text(self, suffix: str, completed: str = "") -> str:
        current = self._current_text()
        if completed:
            return f"{completed}；{current}{suffix}"
        return f"{current}{suffix}"

    def _current_text(self) -> str:
        last = self.log[-1]
        action = last["action_type"]
        if action == "wait":
            if last["event_type"] == "queue":
                return f"正在排队：{last['event_text'][:40]}"
            if last["event_type"] == "hold_music":
                if self.goal.kind is GoalKind.QUERY:
                    return f"正在等待「{self.goal.description}」查询结果"
                return "正在等待接通人工客服"
            return "正在等待"
        if action == "dtmf":
            return f"正在按键导航（按 {last['action_value']}）"
        if action == "speak":
            return f"正在语音导航（说“{last['action_value']}”）"
        if action == "request_human":
            return "正在请求转人工"
        if action == "report":
            return f"正在继续「{self.goal.description}」"
        return "进行中"
