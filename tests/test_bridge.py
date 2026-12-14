from __future__ import annotations

import unittest

from agent.bridge import BridgeSession, event_from_payload
from agent.types import EventType


class BridgeSessionTests(unittest.TestCase):
    def test_menu_option_presses_dtmf(self) -> None:
        bridge = BridgeSession()
        response = bridge.push(
            {
                "type": "prompt",
                "text": "请按1，转人工请按0",
                "meta": {"options": [{"digit": "0", "label": "转人工"}]},
            }
        )
        self.assertEqual(response["action"]["type"], "dtmf")
        self.assertEqual(response["action"]["value"], "0")
        self.assertFalse(response["done"])
        self.assertIn("按键导航", response["progress"]["summary"])

    def test_human_event_hands_off(self) -> None:
        bridge = BridgeSession()
        response = bridge.push({"type": "human", "text": "您好"})
        self.assertEqual(response["action"]["type"], "handoff")
        self.assertTrue(response["done"])
        self.assertEqual(response["summary"]["outcome"], "human")
        self.assertIn("已到达真人客服", response["summary"]["summary"])

    def test_verification_hands_off(self) -> None:
        bridge = BridgeSession()
        response = bridge.push(
            {
                "type": "prompt",
                "text": "请输入身份证号后四位",
                "meta": {"verification": True},
            }
        )
        self.assertEqual(response["action"]["type"], "handoff")
        self.assertEqual(response["summary"]["outcome"], "verification_handoff")
        self.assertIn("身份核验", response["summary"]["summary"])

    def test_query_goal_reports_answer(self) -> None:
        bridge = BridgeSession(goal="查话费")
        text = "您当前话费余额为 58.30 元"
        response = bridge.push(
            {
                "type": "prompt",
                "text": text,
                "meta": {"goal_reached": True, "answer": text},
            }
        )
        self.assertEqual(response["action"]["type"], "report")
        self.assertTrue(response["done"])
        self.assertEqual(response["summary"]["outcome"], "goal_reached")
        self.assertTrue(response["summary"]["goal_reached"])
        self.assertIn("58.30", response["summary"]["result"])
        self.assertIn("已完成", response["summary"]["summary"])
        self.assertEqual(response["progress"]["goal_kind"], "query")

    def test_query_then_handoff_chain_stays_open(self) -> None:
        bridge = BridgeSession(goals=["查话费", "转人工"])
        self.assertEqual(bridge.goal, "查话费 → 转人工")
        self.assertEqual(bridge.goal_kind, "mixed")

        first = bridge.push(
            {
                "type": "prompt",
                "text": "话费查询请按1，转人工请按0",
                "meta": {
                    "options": [
                        {"digit": "1", "label": "话费查询"},
                        {"digit": "0", "label": "转人工"},
                    ]
                },
            }
        )
        self.assertEqual(first["action"]["value"], "1")
        self.assertFalse(first["done"])

        result = bridge.push(
            {
                "type": "prompt",
                "text": "您当前话费余额为 58.30 元",
                "meta": {"goal_reached": True},
            }
        )
        self.assertEqual(result["action"]["type"], "report")
        self.assertFalse(result["done"])
        self.assertIsNone(result["summary"])
        self.assertEqual(result["progress"]["active_goal"], "转人工")
        self.assertEqual(
            [goal["status"] for goal in result["progress"]["goals"]],
            ["reached", "pending"],
        )
        self.assertIn("58.30", result["progress"]["result"])

        next_menu = bridge.push(
            {
                "type": "prompt",
                "text": "转人工请按0，结束请按9",
                "meta": {
                    "options": [
                        {"digit": "0", "label": "转人工"},
                        {"digit": "9", "label": "结束"},
                    ]
                },
            }
        )
        self.assertEqual(next_menu["action"]["value"], "0")
        self.assertFalse(next_menu["done"])

        human = bridge.push({"type": "human", "text": "您好，客服为您服务"})
        self.assertEqual(human["action"]["type"], "handoff")
        self.assertTrue(human["done"])
        self.assertTrue(human["summary"]["goal_reached"])
        self.assertEqual(human["summary"]["outcome"], "goal_reached")
        self.assertEqual(
            [goal["status"] for goal in human["summary"]["goals"]],
            ["reached", "reached"],
        )
        self.assertIn("已完成全部目标", human["summary"]["summary"])

    def test_chain_from_arrow_text(self) -> None:
        bridge = BridgeSession(goal="查话费 → 转人工")
        self.assertEqual([goal.description for goal in bridge.goal_specs], ["查话费", "转人工"])

    def test_chain_rejects_kind_override(self) -> None:
        with self.assertRaises(ValueError):
            BridgeSession(goals=["查话费", "转人工"], goal_kind="query")

    def test_unknown_event_rejected(self) -> None:
        with self.assertRaises(ValueError):
            BridgeSession().push({"type": "bogus"})

    def test_event_from_payload(self) -> None:
        event = event_from_payload({"type": "prompt", "text": "hi", "meta": {"voice": True}})
        self.assertEqual(event.type, EventType.PROMPT)
        self.assertTrue(event.meta["voice"])

    def test_push_reports_elapsed_and_source(self) -> None:
        bridge = BridgeSession(goal="查话费")
        response = bridge.push(
            {"type": "prompt", "text": "话费查询请按1，转人工请按0"}
        )
        self.assertEqual(response["action"]["type"], "dtmf")
        self.assertEqual(response["action"]["value"], "1")
        self.assertGreaterEqual(response["elapsed_ms"], 0.0)
        self.assertEqual(response["decision_source"], "rule")


if __name__ == "__main__":
    unittest.main()
