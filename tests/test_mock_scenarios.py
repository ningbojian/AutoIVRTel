"""Offline mirror of the Android mock-call scripts.

Keep the prompt strings in sync with MockScenarios.kt in AutoIVRTel-Android.
"""
from __future__ import annotations

import unittest

from agent.bridge import BridgeSession


def prompt(text: str) -> dict:
    return {"type": "prompt", "text": text}


def human(text: str) -> dict:
    return {"type": "human", "text": text}


class MockScenarioTests(unittest.TestCase):
    def test_carrier_query_then_handoff(self) -> None:
        bridge = BridgeSession(goals=["查话费", "转人工"])
        self.assertEqual(
            bridge.push(prompt("欢迎致电模拟运营商。话费流量查询请按1，转人工请按0。"))[
                "action"
            ]["value"],
            "1",
        )
        self.assertEqual(
            bridge.push(prompt("话费查询请按1，流量查询请按2，转人工请按0。"))["action"][
                "value"
            ],
            "1",
        )
        report = bridge.push(prompt("您当前话费余额为58.30元。"))
        self.assertEqual(report["action"]["type"], "report")
        self.assertFalse(report["done"])
        self.assertEqual(report["progress"]["active_goal"], "转人工")
        self.assertEqual(
            bridge.push(
                prompt("话费查询请按1，流量查询请按2，转人工请按0，结束请按9。")
            )["action"]["value"],
            "0",
        )
        waiting = bridge.push(prompt("正在为您转接人工客服，请稍候。"))
        self.assertEqual(waiting["action"]["type"], "wait")
        self.assertFalse(waiting["done"])
        done = bridge.push(human("您好，客服为您服务，请问有什么可以帮您？"))
        self.assertTrue(done["done"])
        self.assertEqual(done["summary"]["outcome"], "goal_reached")
        self.assertIn("58.30", done["summary"]["result"])

    def test_carrier_query_chain(self) -> None:
        bridge = BridgeSession(goals=["查话费", "查流量"])
        bridge.push(prompt("欢迎致电模拟运营商。话费流量查询请按1，转人工请按0。"))
        bridge.push(prompt("话费查询请按1，流量查询请按2，转人工请按0。"))
        first = bridge.push(prompt("您当前话费余额为58.30元。"))
        self.assertEqual(first["progress"]["active_goal"], "查流量")
        self.assertEqual(
            bridge.push(
                prompt("话费查询请按1，流量查询请按2，转人工请按0，结束请按9。")
            )["action"]["value"],
            "2",
        )
        done = bridge.push(prompt("您本月剩余流量为12.5GB。"))
        self.assertEqual(done["action"]["type"], "report")
        self.assertTrue(done["done"])
        self.assertIn("58.30", done["summary"]["result"])
        self.assertIn("12.5GB", done["summary"]["result"])

    def test_bank_bill_then_handoff(self) -> None:
        bridge = BridgeSession(goals=["查账单", "转人工"])
        self.assertEqual(
            bridge.push(prompt("欢迎致电模拟银行。账单查询请按1，转人工请按0。"))["action"][
                "value"
            ],
            "1",
        )
        report = bridge.push(
            prompt("您本月账单金额为286.40元，最低还款额为28.64元。")
        )
        self.assertEqual(report["action"]["type"], "report")
        self.assertIn("286.40", report["progress"]["result"])
        self.assertEqual(
            bridge.push(prompt("账单查询请按1，转人工请按0，结束请按9。"))["action"][
                "value"
            ],
            "0",
        )
        bridge.push(prompt("正在为您转接人工客服，请稍候。"))
        done = bridge.push(human("您好，这里是模拟银行客服，请问有什么可以帮您？"))
        self.assertTrue(done["done"])
        self.assertEqual(done["summary"]["outcome"], "goal_reached")

    def test_identity_check_stops_immediately(self) -> None:
        bridge = BridgeSession(goals=["查话费"])
        bridge.push(prompt("话费查询请按1，转人工请按0。"))
        done = bridge.push(prompt("为保障您的账户安全，请输入身份证号后四位。"))
        self.assertEqual(done["action"]["type"], "handoff")
        self.assertTrue(done["done"])
        self.assertEqual(done["summary"]["outcome"], "verification_handoff")
        self.assertFalse(done["summary"]["goal_reached"])


if __name__ == "__main__":
    unittest.main()
