from __future__ import annotations

import json
import unittest
from pathlib import Path

from agent.policy import RuleBasedPolicy
from agent.session import Session, SessionResult
from agent.simulator import SimulatorTransport
from agent.types import CallGoal

TREES = Path(__file__).resolve().parents[1] / "agent" / "trees"


def run_tree(
    name: str,
    goal: str = "转人工",
    goal_kind=None,
    goals: list[str] | None = None,
) -> SessionResult:
    tree = json.loads((TREES / name).read_text(encoding="utf-8"))
    if goals is None:
        policy = RuleBasedPolicy(goal=goal, goal_kind=goal_kind)
        specs = policy.goal_spec
    else:
        specs = [CallGoal.from_text(item) for item in goals]
        policy = RuleBasedPolicy(
            goal=specs[0].description, goal_kind=specs[0].kind
        )
    session = Session(
        SimulatorTransport(tree),
        policy,
        max_steps=40,
        goal=specs,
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

    def test_carrier_balance_goal_reaches_result(self) -> None:
        result = run_tree("carrier.json", goal="查话费")
        self.assertTrue(result.goal_reached)
        self.assertFalse(result.reached_human)
        self.assertEqual(result.outcome, "goal_reached")
        self.assertIn("58.30", result.result_text)
        self.assertIn("已完成", result.summary)
        self.assertEqual(result.log[0]["action_value"], "1")
        self.assertEqual(result.log[1]["action_value"], "1")
        self.assertEqual(result.log[-1]["action_type"], "report")

    def test_carrier_data_goal_reaches_result(self) -> None:
        result = run_tree("carrier.json", goal="查流量")
        self.assertTrue(result.goal_reached)
        self.assertEqual(result.outcome, "goal_reached")
        self.assertIn("12.6GB", result.result_text)
        self.assertEqual(result.log[1]["action_value"], "2")

    def test_carrier_plan_goal_reaches_result(self) -> None:
        result = run_tree("carrier.json", goal="查套餐")
        self.assertTrue(result.goal_reached)
        self.assertEqual(result.outcome, "goal_reached")
        self.assertIn("套餐", result.result_text)
        self.assertEqual(result.log[0]["action_value"], "2")

    def test_query_goal_falling_back_to_human_is_not_goal_reached(self) -> None:
        result = run_tree("hold_long.json", goal="查话费")
        self.assertTrue(result.reached_human)
        self.assertFalse(result.goal_reached)
        self.assertEqual(result.outcome, "human")
        self.assertIn("尚未自动获取到", result.summary)

    def test_bank_bill_goal_reaches_result(self) -> None:
        result = run_tree("bank.json", goal="查账单")
        self.assertTrue(result.goal_reached)
        self.assertIn("3,280.50", result.result_text)
        self.assertEqual(result.outcome, "goal_reached")

    def test_voice_query_goal_uses_speech_and_result(self) -> None:
        result = run_tree("voice_carrier.json", goal="查流量")
        self.assertTrue(result.goal_reached)
        self.assertIn("12.6GB", result.result_text)
        self.assertTrue(any(record["action_type"] == "speak" for record in result.log))

    def test_query_then_handoff_chain(self) -> None:
        result = run_tree("carrier.json", goals=["查话费", "转人工"])
        self.assertTrue(result.goal_reached)
        self.assertTrue(result.reached_human)
        self.assertEqual(result.outcome, "goal_reached")
        self.assertEqual(
            [goal["status"] for goal in result.goals], ["reached", "reached"]
        )
        self.assertIn("58.30", result.result_text)
        self.assertIn("已完成全部目标", result.summary)
        self.assertEqual(result.log[-1]["action_type"], "handoff")

    def test_query_then_query_chain(self) -> None:
        result = run_tree("carrier.json", goals=["查话费", "查流量"])
        self.assertTrue(result.goal_reached)
        self.assertFalse(result.reached_human)
        self.assertEqual(result.outcome, "goal_reached")
        self.assertIn("58.30", result.result_text)
        self.assertIn("12.6GB", result.result_text)
        self.assertEqual(
            [goal["status"] for goal in result.goals], ["reached", "reached"]
        )

    def test_three_goal_chain(self) -> None:
        result = run_tree("carrier.json", goals=["查话费", "查流量", "转人工"])
        self.assertTrue(result.goal_reached)
        self.assertTrue(result.reached_human)
        self.assertEqual(len(result.goals), 3)
        self.assertEqual(
            [goal["status"] for goal in result.goals],
            ["reached", "reached", "reached"],
        )

    def test_chain_falling_back_to_human_does_not_fake_query(self) -> None:
        result = run_tree("hold_long.json", goals=["查话费", "转人工"])
        self.assertTrue(result.reached_human)
        self.assertFalse(result.goal_reached)
        self.assertEqual(result.outcome, "partial")
        self.assertEqual(
            [goal["status"] for goal in result.goals], ["unresolved", "reached"]
        )
        self.assertIn("未获取到结果", result.summary)
        self.assertIn("请接管", result.summary)

    def test_chain_stops_when_result_has_no_continuation(self) -> None:
        tree = {
            "start": "welcome",
            "human_fallback": "transfer",
            "nodes": {
                "welcome": {
                    "type": "menu",
                    "prompt": "话费查询请按1，转人工请按0",
                    "options": [
                        {"digit": "1", "label": "话费查询", "next": "balance"},
                        {"digit": "0", "label": "转人工", "next": "transfer"},
                    ],
                },
                "balance": {"type": "result", "prompt": "余额 10 元"},
                "transfer": {
                    "type": "hold",
                    "music_ticks": 1,
                    "next": "human",
                },
                "human": {"type": "human", "prompt": "您好"},
            },
        }
        goals = [CallGoal.from_text("查话费"), CallGoal.from_text("转人工")]
        session = Session(
            SimulatorTransport(tree),
            RuleBasedPolicy(goal="查话费"),
            goal=goals,
        )
        result = session.run()
        self.assertFalse(result.goal_reached)
        self.assertFalse(result.reached_human)
        self.assertEqual(result.outcome, "partial")
        self.assertEqual(
            [goal["status"] for goal in result.goals], ["reached", "unresolved"]
        )
        self.assertIn("余额 10 元", result.result_text)

    def test_bank_bill_then_handoff_chain(self) -> None:
        result = run_tree("bank.json", goals=["查账单", "转人工"])
        self.assertTrue(result.goal_reached)
        self.assertTrue(result.reached_human)
        self.assertIn("3,280.50", result.result_text)

    def test_voice_query_then_handoff_chain(self) -> None:
        result = run_tree("voice_carrier.json", goals=["查流量", "转人工"])
        self.assertTrue(result.goal_reached)
        self.assertTrue(result.reached_human)
        self.assertIn("12.6GB", result.result_text)
        self.assertTrue(any(record["action_type"] == "speak" for record in result.log))


if __name__ == "__main__":
    unittest.main()
