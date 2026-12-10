from __future__ import annotations

import json
import unittest
from pathlib import Path

from agent.policy import RuleBasedPolicy
from agent.session import Session, SessionResult
from agent.simulator import SimulatorTransport

TREES = Path(__file__).resolve().parents[1] / "agent" / "trees"


def run_tree(name: str) -> SessionResult:
    tree = json.loads((TREES / name).read_text(encoding="utf-8"))
    session = Session(
        SimulatorTransport(tree),
        RuleBasedPolicy(goal="转人工"),
        max_steps=40,
    )
    return session.run()


class SessionTests(unittest.TestCase):
    def test_bank_tree_reaches_human(self) -> None:
        result = run_tree("bank.json")
        self.assertTrue(result.reached_human)
        self.assertLess(result.steps, 20)
        self.assertEqual(result.log[-1]["action_type"], "handoff")

    def test_voice_menu_uses_speech(self) -> None:
        result = run_tree("voice_carrier.json")
        self.assertTrue(result.reached_human)
        self.assertTrue(any(record["action_type"] == "speak" for record in result.log))

    def test_loop_guard_escalates_to_human(self) -> None:
        result = run_tree("loop_guard.json")
        self.assertTrue(result.reached_human)
        self.assertTrue(any(record["action_type"] == "request_human" for record in result.log))


if __name__ == "__main__":
    unittest.main()
