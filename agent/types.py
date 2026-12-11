"""Core event and action types shared by every transport."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence


class EventType(str, Enum):
    CALL_CONNECTED = "call_connected"
    RINGBACK = "ringback"
    PROMPT = "prompt"
    HOLD_MUSIC = "hold_music"
    QUEUE = "queue"
    HUMAN = "human"
    USER_TAKEOVER = "user_takeover"
    CALL_ENDED = "call_ended"


class ActionType(str, Enum):
    WAIT = "wait"
    DTMF = "dtmf"
    SPEAK = "speak"
    REQUEST_HUMAN = "request_human"
    HANDOFF = "handoff"
    REPORT = "report"
    END_CALL = "end_call"


HUMAN_KEYWORDS = ("人工", "客服", "顾问", "operator", "agent", "representative")


class GoalKind(str, Enum):
    HANDOFF = "handoff"
    QUERY = "query"


@dataclass(frozen=True)
class CallGoal:
    """What the user asked the agent to accomplish.

    ``handoff`` succeeds when a human answers; ``query`` succeeds when the IVR
    delivers the requested information (balance, data usage, plan, ...).
    """

    description: str = "转人工"
    kind: GoalKind = GoalKind.HANDOFF
    keywords: tuple[str, ...] = HUMAN_KEYWORDS
    answer_keywords: tuple[str, ...] = ()

    @classmethod
    def from_text(
        cls, text: str, kind: GoalKind | str | None = None
    ) -> "CallGoal":
        description = (text or "转人工").strip() or "转人工"
        lowered = description.lower()
        requested: GoalKind | None = None
        if kind and str(kind) != "auto":
            requested = kind if isinstance(kind, GoalKind) else GoalKind(kind)

        if any(word in description for word in ("话费", "余额", "账单", "费用", "欠费")):
            keywords = ("话费", "余额", "账单", "费用", "欠费")
            answer_keywords = ("余额", "话费", "欠费", "元")
            inferred = GoalKind.QUERY
        elif any(word in description for word in ("流量", "上网", "数据")):
            keywords = ("流量", "上网", "数据")
            answer_keywords = ("流量", "GB", "MB", "剩余")
            inferred = GoalKind.QUERY
        elif any(word in description for word in ("套餐", "资费")):
            keywords = ("套餐", "资费")
            answer_keywords = ("套餐", "资费", "包含")
            inferred = GoalKind.QUERY
        elif any(word in lowered for word in HUMAN_KEYWORDS):
            keywords = HUMAN_KEYWORDS
            answer_keywords = ()
            inferred = GoalKind.HANDOFF
        elif any(word in description for word in ("查", "查询", "看", "多少")):
            core = description
            for prefix in (
                "帮我查询",
                "帮我查",
                "查一下",
                "查询",
                "看一下",
                "查",
                "看",
            ):
                if core.startswith(prefix):
                    core = core[len(prefix) :]
                    break
            core = core.removeprefix("我的").removeprefix("一下")
            keywords = tuple(word for word in (core, description) if word)
            answer_keywords = keywords
            inferred = GoalKind.QUERY
        else:
            keywords = (description,)
            answer_keywords = (description,)
            inferred = GoalKind.HANDOFF

        if requested is None and any(
            word in description
            for word in (
                "办理",
                "取消",
                "开通",
                "修改",
                "变更",
                "更改",
                "退订",
                "投诉",
                "挂失",
                "改",
                "换",
                "升级",
            )
        ):
            # "办理/取消/修改"类目标通常需要人工处理，不当作自助查询。
            inferred = GoalKind.HANDOFF

        if requested is not None:
            inferred = requested
            if requested is GoalKind.QUERY and description not in keywords:
                keywords = (description, *keywords)
        return cls(
            description=description,
            kind=inferred,
            keywords=tuple(dict.fromkeys(word for word in keywords if word)),
            answer_keywords=tuple(
                dict.fromkeys(word for word in answer_keywords if word)
            ),
        )


@dataclass(frozen=True)
class Event:
    type: EventType
    text: str = ""
    meta: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    type: ActionType
    value: str = ""
    reason: str = ""


GOAL_SEPARATORS = ("→", "->", "=>", "然后", "再", ",", "，", ";", "；")


def split_goal_texts(text: str) -> list[str]:
    """Split a chain like ``"查话费 → 转人工"`` into ordered goal texts."""
    parts = [str(text or "")]
    for separator in GOAL_SEPARATORS:
        parts = [piece for part in parts for piece in part.split(separator)]
    return [piece.strip() for piece in parts if piece.strip()]


def build_goals(
    texts: Sequence[str] | str, kind: GoalKind | str | None = None
) -> list[CallGoal]:
    """Build an ordered goal list; ``kind`` may only override a single goal."""
    raw = [texts] if isinstance(texts, str) else list(texts)
    expanded = [
        piece for text in raw for piece in (split_goal_texts(text) or [str(text)])
    ]
    if not expanded:
        expanded = ["转人工"]
    if kind and str(kind) != "auto" and len(expanded) > 1:
        raise ValueError("goal kind override only supports a single goal")
    goals = [
        CallGoal.from_text(text, kind if index == 0 else None)
        for index, text in enumerate(expanded)
    ]
    handoff_indexes = [
        index for index, goal in enumerate(goals) if goal.kind is GoalKind.HANDOFF
    ]
    if handoff_indexes and handoff_indexes != [len(goals) - 1]:
        raise ValueError("handoff goal must be last in a chain")
    return goals
