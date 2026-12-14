"""Minimal HTTP bridge between an Android executor and the decision engine.

The executor (on the phone) sends recognized events; the bridge returns one
structured action. Text-only by design: audio capture, ASR and TTS stay on
the device. Binds to 127.0.0.1 by default; put a token in front of it before
exposing it on a LAN.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .intake import IntakeSession
from .policy import RuleBasedPolicy
from .session import Session
from .text_understanding import is_voice_prompt, parse_menu_options
from .types import Event, EventType, build_goals


def event_from_payload(payload: dict) -> Event:
    type_value = payload.get("type")
    try:
        event_type = EventType(type_value)
    except ValueError:
        raise ValueError(f"unknown event type: {type_value}") from None
    text = str(payload.get("text", ""))
    meta = dict(payload.get("meta") or {})
    if event_type is EventType.PROMPT:
        # Real executors only send text; recover menu structure from it.
        if not meta.get("options"):
            options = parse_menu_options(text)
            if options:
                meta["options"] = options
        if not meta.get("voice") and is_voice_prompt(text):
            meta["voice"] = True
    return Event(event_type, text=text, meta=meta)


class BridgeSession:
    """One live call: policy state, event history and decision log."""

    def __init__(
        self,
        goal: str = "转人工",
        policy=None,
        goal_kind: str | None = None,
        goals: list[str] | str | None = None,
    ) -> None:
        self.call_id = uuid.uuid4().hex
        self.goal_specs = build_goals(goals if goals is not None else goal, goal_kind)
        self.goal = " → ".join(spec.description for spec in self.goal_specs)
        kinds = {spec.kind.value for spec in self.goal_specs}
        self.goal_kind = kinds.pop() if len(kinds) == 1 else "mixed"
        first = self.goal_specs[0]
        self.session = Session(
            transport=None,
            policy=policy
            or RuleBasedPolicy(goal=first.description, goal_kind=first.kind),
            goal=self.goal_specs,
        )
        self.done = False

    def push(self, payload: dict) -> dict:
        if self.done:
            raise ValueError("call already finished")
        start = time.perf_counter()
        event = event_from_payload(payload)
        action = self.session.step(event)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        self.done = self.session.finished
        response = {
            "action": {
                "type": action.type.value,
                "value": action.value,
                "reason": action.reason,
            },
            "done": self.done,
            "elapsed_ms": elapsed_ms,
            "decision_source": getattr(
                self.session.policy, "last_decision_source", None
            ),
            "progress": self.session.progress(),
            "summary": None,
        }
        if self.done:
            response["summary"] = self.summary()
        return response

    def summary(self) -> dict:
        result = self.session.result()
        return {
            "call_id": self.call_id,
            "goal": self.goal,
            "goal_kind": self.goal_kind,
            "goal_reached": result.goal_reached,
            "goals": result.goals,
            "result": result.result_text or None,
            "steps": result.steps,
            "outcome": result.outcome,
            "reached_human": result.reached_human,
            "summary": result.summary,
        }


class BridgeHandler(BaseHTTPRequestHandler):
    sessions: dict[str, BridgeSession] = {}
    intake_sessions: dict[str, IntakeSession] = {}
    policy_factory = staticmethod(
        lambda goal, goal_kind=None: RuleBasedPolicy(
            goal=goal, goal_kind=goal_kind
        )
    )

    def _send(self, status: int, payload: dict | None = None) -> None:
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        try:
            body = self.rfile.read(length).decode("utf-8")
        except UnicodeDecodeError:
            raise json.JSONDecodeError("body must be UTF-8", "", 0) from None
        return json.loads(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"ok": True, "calls": len(self.sessions)})
            return
        if self.path.startswith("/calls/"):
            bridge = self.sessions.get(self.path.split("/")[2])
            if bridge is None:
                self._send(404, {"error": "call not found"})
                return
            self._send(200, bridge.summary())
            return
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        try:
            payload = self._read_json()
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid JSON body"})
            return

        if self.path == "/intake":
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip():
                self._send(400, {"error": "text is required"})
                return
            intake_id = payload.get("intake_id")
            if intake_id is not None and str(intake_id) != "":
                key = str(intake_id)
                intake = self.intake_sessions.get(key)
                if intake is None:
                    self._send(404, {"error": "intake not found"})
                    return
            else:
                key = uuid.uuid4().hex
                intake = IntakeSession()
                self.intake_sessions[key] = intake
            self._send(200, {"intake_id": key, **intake.handle(text)})
            return

        if self.path == "/calls":
            goal = str(payload.get("goal") or "转人工")
            goals_payload = payload.get("goals")
            goal_kind = payload.get("goal_kind")
            if goals_payload is not None and not isinstance(
                goals_payload, (list, tuple, str)
            ):
                self._send(400, {"error": "goals must be a list or string"})
                return
            try:
                specs = build_goals(
                    goals_payload if goals_payload is not None else goal, goal_kind
                )
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
                return
            first = specs[0]
            try:
                bridge = BridgeSession(
                    goal=goal,
                    goals=goals_payload,
                    goal_kind=goal_kind,
                    policy=self.policy_factory(first.description, first.kind),
                )
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
                return
            self.sessions[bridge.call_id] = bridge
            self._send(
                201,
                {
                    "call_id": bridge.call_id,
                    "goal": bridge.goal,
                    "goal_kind": bridge.goal_kind,
                    "goals": [spec.description for spec in bridge.goal_specs],
                },
            )
            return

        if self.path.startswith("/calls/") and self.path.endswith("/events"):
            call_id = self.path.split("/")[2]
            bridge = self.sessions.get(call_id)
            if bridge is None:
                self._send(404, {"error": "call not found"})
                return
            try:
                self._send(200, bridge.push(payload))
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
            return

        self._send(404, {"error": "not found"})

    def do_DELETE(self) -> None:  # noqa: N802
        if self.path.startswith("/intake/"):
            intake_id = self.path.split("/")[2]
            if self.intake_sessions.pop(intake_id, None) is None:
                self._send(404, {"error": "intake not found"})
                return
            self._send(204)
            return
        if self.path.startswith("/calls/"):
            call_id = self.path.split("/")[2]
            if self.sessions.pop(call_id, None) is None:
                self._send(404, {"error": "call not found"})
                return
            self._send(204)
            return
        self._send(404, {"error": "not found"})

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="autivrtel-bridge",
        description="Expose the decision engine over HTTP for an Android executor.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: localhost)")
    parser.add_argument("--port", type=int, default=8765, help="bind port")
    parser.add_argument("--policy", choices=["rule", "llm"], default="rule")
    args = parser.parse_args(argv)

    if args.policy == "llm":
        try:
            from .llm import OpenAICompatibleClient
            from .policy import LLMPolicy

            client = OpenAICompatibleClient.from_env()
            decision_cache: dict = {}
            BridgeHandler.policy_factory = staticmethod(
                lambda goal, goal_kind=None: LLMPolicy(
                    client,
                    goal=goal,
                    goal_kind=goal_kind,
                    cache=decision_cache,
                )
            )
        except RuntimeError as exc:
            print(f"配置错误: {exc}", file=sys.stderr)
            return 2
    else:
        BridgeHandler.policy_factory = staticmethod(
            lambda goal, goal_kind=None: RuleBasedPolicy(
                goal=goal, goal_kind=goal_kind
            )
        )

    server = ThreadingHTTPServer((args.host, args.port), BridgeHandler)
    print(f"AutoIVRTel bridge listening on http://{args.host}:{args.port} (policy={args.policy})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
