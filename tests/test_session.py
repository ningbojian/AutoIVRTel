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
        self.assertEqual(result.outcome, "human")
        self.assertLess(result.steps, 20)
        self.assertGreater(result.elapsed_s, 0)
        self.assertIn("已到达真人客服", result.summary)
        self.assertEqual(result.log[-1]["action_type"], "handoff")

    def test_carrier_tree_prefers_human_option(self) -> None:
        result = run_tree("carrier.json")
        self.assertTrue(result.reached_human)
        self.assertEqual(result.outcome, "human")
        self.assertEqual(result.log[0]["action_value"], "0")
        self.assertGreaterEqual(result.elapsed_s, 12)

    def test_voice_menu_uses_speech(self) -> None:
        result = run_tree("voice_carrier.json")
        self.assertTrue(result.reached_human)
        self.assertTrue(any(record["action_type"] == "speak" for record in result.log))

    def test_loop_guard_escalates_to_human(self) -> None:
        result = run_tree("loop_guard.json")
        self.assertTrue(result.reached_human)
        self.assertTrue(
            any(record["action_type"] == "request_human" for record in result.log)
        )

    def test_identity_verification_hands_off(self) -> None:
        result = run_tree("identity_check.json")
        self.assertFalse(result.reached_human)
        self.assertEqual(result.outcome, "verification_handoff")
        self.assertEqual(result.log[-1]["action_type"], "handoff")
        self.assertIn("verification", result.log[-1]["reason"])
        self.assertIn("身份核验", result.summary)
        self.assertIn("未输入", result.summary)

    def test_long_hold_waits_then_reaches_human(self) -> None:
        result = run_tree("hold_long.json")
        self.assertTrue(result.reached_human)
        holds = [record for record in result.log if record["event_type"] == "hold_music"]
        self.assertEqual(len(holds), 5)
        waits = [record for record in result.log if record["action_type"] == "wait"]
        self.assertGreaterEqual(len(waits), 5)
        self.assertGreaterEqual(result.elapsed_s, 15)


if __name__ == "__main__":
    unittest.main()
