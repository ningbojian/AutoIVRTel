"""A deterministic IVR simulator used for offline evaluation."""
from __future__ import annotations

from .types import Action, ActionType, Event, EventType


class SimulatorTransport:
    """Drives a JSON IVR tree and exchanges events/actions with the session.

    Node types:
      menu  - plays a prompt and waits for DTMF/Speak input
      hold  - emits hold music for N ticks, then moves to ``next``
      queue - emits a queue announcement, then moves to ``next``
      human - emits a HUMAN event and ends the call
      end   - emits CALL_ENDED
    """

    def __init__(self, tree: dict) -> None:
        self.tree = tree
        self.nodes = tree["nodes"]
        if tree["start"] not in self.nodes:
            raise ValueError(f"unknown start node: {tree['start']}")
        self.current = tree["start"]
        self.awaiting_menu = False
        self.hold_left = 0
        self.done = False
        self.reached_human = False
        self.human_fallback = tree.get("human_fallback") or (
            "transfer" if "transfer" in self.nodes else "human"
        )
        if self.human_fallback not in self.nodes:
            raise ValueError(f"unknown human fallback: {self.human_fallback}")

    def next_event(self) -> Event | None:
        if self.done:
            return None
        node = self.nodes[self.current]
        kind = node["type"]

        if kind == "menu":
            self.awaiting_menu = True
            return Event(
                EventType.PROMPT,
                node.get("prompt", ""),
                {"options": node.get("options", []), "voice": bool(node.get("voice", False))},
            )

        if kind == "hold":
            if self.hold_left <= 0:
                self.hold_left = int(node.get("music_ticks", 1))
            self.hold_left -= 1
            if self.hold_left > 0:
                return Event(EventType.HOLD_MUSIC, "hold music")
            self.current = node["next"]
            return self.next_event()

        if kind == "queue":
            self.current = node["next"]
            return Event(EventType.QUEUE, node.get("prompt", ""))

        if kind == "human":
            self.done = True
            self.reached_human = True
            return Event(EventType.HUMAN, node.get("prompt", ""))

        if kind == "end":
            self.done = True
            return Event(EventType.CALL_ENDED, node.get("prompt", ""))

        raise ValueError(f"unknown node type: {kind}")

    def apply(self, action: Action) -> None:
        if self.done:
            return
        node = self.nodes[self.current]

        if action.type is ActionType.DTMF:
            self.awaiting_menu = False
            for option in node.get("options", []):
                if str(option["digit"]) == str(action.value):
                    self.current = option["next"]
                    return
            return

        if action.type is ActionType.SPEAK:
            for option in node.get("voice_options", []):
                if any(keyword in action.value for keyword in option.get("keywords", [])):
                    self.current = option["next"]
                    return
            return

        if action.type is ActionType.REQUEST_HUMAN:
            self.current = self.human_fallback
            self.awaiting_menu = False
            return

        if action.type in (ActionType.HANDOFF, ActionType.END_CALL):
            self.done = True
