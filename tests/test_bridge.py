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

    def test_unknown_event_rejected(self) -> None:
        with self.assertRaises(ValueError):
            BridgeSession().push({"type": "bogus"})

    def test_event_from_payload(self) -> None:
        event = event_from_payload({"type": "prompt", "text": "hi", "meta": {"voice": True}})
        self.assertEqual(event.type, EventType.PROMPT)
        self.assertTrue(event.meta["voice"])


if __name__ == "__main__":
    unittest.main()
