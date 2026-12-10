"""Core event and action types shared by every transport."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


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
    END_CALL = "end_call"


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


@dataclass(frozen=True)
class CallGoal:
    description: str = "转人工"
