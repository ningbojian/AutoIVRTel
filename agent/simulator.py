"""A deterministic IVR simulator used for offline evaluation."""
from __future__ import annotations

from .types import Action, ActionType, Event, EventType

HOLD_TICK_SECONDS = 3.0
QUEUE_SECONDS = 3.0


class SimulatorTransport:
    """Drives a JSON IVR tree and exchanges events/actions with the session.

    Node types:
      menu   - plays a prompt and waits for DTMF/Speak input
      verify - identity-verification prompt; the agent must hand off
      result - delivers the requested answer; the agent should report it
      hold   - emits hold music for N ticks, then moves to ``next``
      queue  - emits a queue announcement, then moves to ``next``
      human  - emits a HUMAN event and ends the call
      end    - emits CALL_ENDED

    ``elapsed_s`` is a rough simulated call duration so the evaluator can
    report time-to-human without real telephony.
    """

    def __init__(self, tree: dict) -> None:
        self.tree = tree
        self.nodes = tree["nodes"]
        if tree["start"] not in self.nodes:
            raise ValueError(f"unknown start node: {tree['start']}")
        self.current = tree["start"]
        self.awaiting_menu = False
        self.hold_left: int | None = None
        self.done = False
        self.reached_human = False
        self.reached_goal = False
        self.elapsed_s = 0.0
        self.human_fallback = tree.get("human_fallback") or (
            "transfer" if "transfer" in self.nodes else "human"
        )
        if self.human_fallback not in self.nodes:
            raise ValueError(f"unknown human fallback: {self.human_fallback}")

    def _emit(self, event: Event, duration_s: float) -> Event:
        self.elapsed_s += duration_s
        return event

    def next_event(self) -> Event | None:
        if self.done:
            return None
        node = self.nodes[self.current]
        kind = node["type"]

        if kind in ("menu", "verify"):
            self.awaiting_menu = True
            text = node.get("prompt", "")
            meta = {"options": node.get("options", [])}
            if kind == "verify":
                meta["verification"] = True
            else:
                meta["voice"] = bool(node.get("voice", False))
            return self._emit(Event(EventType.PROMPT, text, meta), 0.8 + len(text) * 0.12)

        if kind == "hold":
            if self.hold_left is None:
                self.hold_left = int(node.get("music_ticks", 1))
            if self.hold_left > 0:
                self.hold_left -= 1
                return self._emit(Event(EventType.HOLD_MUSIC, "hold music"), HOLD_TICK_SECONDS)
            self.hold_left = None
            self.current = node["next"]
            return self.next_event()

        if kind == "queue":
            self.current = node["next"]
            return self._emit(Event(EventType.QUEUE, node.get("prompt", "")), QUEUE_SECONDS)

        if kind == "result":
            self.reached_goal = True
            if not node.get("next"):
                self.done = True
            text = node.get("prompt", "")
            return self._emit(
                Event(
                    EventType.PROMPT,
                    text,
                    {"goal_reached": True, "answer": text},
                ),
                0.8 + len(text) * 0.12,
            )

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

        if action.type is ActionType.HANDOFF:
            self.done = True

        if action.type is ActionType.REPORT:
            self.reached_goal = True
            if node.get("next"):
                self.current = node["next"]
            else:
                self.done = True

        if action.type is ActionType.END_CALL:
            self.done = True
