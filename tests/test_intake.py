from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from agent.bridge import BridgeHandler
from agent.intake import IntakeSession


class IntakeSessionTests(unittest.TestCase):
    def test_clear_query_ready_immediately(self) -> None:
        session = IntakeSession()
        result = session.handle("帮我查一下话费")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["查话费"])
        self.assertEqual(result["intents"], ["查话费"])
        self.assertEqual(result["missing_slots"], [])
        self.assertEqual(result["risk"], "low")
        self.assertFalse(result["requires_confirmation"])
        self.assertIn("查话费", result["reply"])
        self.assertEqual(result["options"], [])

    def test_ambiguous_query_asks_for_choice_then_numeric_reply(self) -> None:
        session = IntakeSession()
        first = session.handle("帮我查一下")
        self.assertFalse(first["ready"])
        self.assertEqual(first["missing_slots"], ["intent"])
        self.assertEqual(
            [option["value"] for option in first["options"]],
            ["查话费", "查流量", "查套餐", "查账单", "转人工"],
        )
        self.assertIn("1", first["reply"])
        self.assertIn("查话费", first["reply"])

        second = session.handle("1")
        self.assertTrue(second["ready"])
        self.assertEqual(second["goals"], ["查话费"])

    def test_data_query_asks_month_and_accepts_spoken_month(self) -> None:
        session = IntakeSession()
        first = session.handle("帮我查流量")
        self.assertFalse(first["ready"])
        self.assertEqual(first["missing_slots"], ["month"])
        self.assertEqual(
            [option["value"] for option in first["options"]],
            ["当月", "上月"],
        )
        self.assertIn("哪个月", first["reply"])

        second = session.handle("上个月")
        self.assertTrue(second["ready"])
        self.assertEqual(second["goals"], ["查上月流量"])
        self.assertEqual(second["filled_slots"], {"month": "上月"})

    def test_month_option_by_number(self) -> None:
        session = IntakeSession()
        session.handle("查流量")
        result = session.handle("2")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["查上月流量"])

    def test_month_mentioned_upfront_skips_question(self) -> None:
        session = IntakeSession()
        result = session.handle("查上月的账单")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["查上月账单"])
        self.assertEqual(result["filled_slots"], {"month": "上月"})

    def test_bill_query_asks_month_then_ready(self) -> None:
        session = IntakeSession()
        first = session.handle("查账单")
        self.assertFalse(first["ready"])
        self.assertEqual(first["missing_slots"], ["month"])
        second = session.handle("当月")
        self.assertTrue(second["ready"])
        self.assertEqual(second["goals"], ["查账单"])

    def test_chain_query_then_handoff_ready_immediately(self) -> None:
        session = IntakeSession()
        result = session.handle("查话费然后转人工")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["查话费", "转人工"])
        self.assertEqual(result["intents"], ["查话费", "转人工"])
        self.assertIn("查话费", result["reply"])
        self.assertIn("转人工", result["reply"])

    def test_handoff_ready_immediately(self) -> None:
        session = IntakeSession()
        result = session.handle("帮我转人工")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["转人工"])

    def test_risky_action_requires_confirmation(self) -> None:
        session = IntakeSession()
        first = session.handle("帮我取消套餐")
        self.assertFalse(first["ready"])
        self.assertEqual(first["risk"], "high")
        self.assertTrue(first["requires_confirmation"])
        self.assertEqual(first["missing_slots"], ["confirmation"])
        self.assertEqual(
            [option["value"] for option in first["options"]],
            ["确认", "取消"],
        )
        self.assertEqual(
            first["filled_slots"],
            {"action": "取消", "target": "套餐"},
        )
        self.assertIn("高风险", first["reply"])
        self.assertIn("套餐", first["reply"])

        second = session.handle("确认")
        self.assertTrue(second["ready"])
        self.assertEqual(second["goals"], ["转人工"])
        self.assertEqual(second["risk"], "high")
        self.assertTrue(second["requires_confirmation"])
        self.assertIn("取消", second["summary"])
        self.assertIn("套餐", second["summary"])

    def test_risky_action_confirmation_by_number(self) -> None:
        session = IntakeSession()
        session.handle("我要办理流量包")
        result = session.handle("1")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["转人工"])

    def test_risky_action_denied_resets(self) -> None:
        session = IntakeSession()
        session.handle("取消套餐")
        result = session.handle("算了")
        self.assertFalse(result["ready"])
        self.assertEqual(result["intents"], [])
        self.assertEqual(result["missing_slots"], ["intent"])
        self.assertIn("已取消", result["reply"])

    def test_risky_action_without_target_asks_target(self) -> None:
        session = IntakeSession()
        first = session.handle("我要取消")
        self.assertFalse(first["ready"])
        self.assertEqual(first["missing_slots"], ["target"])
        self.assertTrue(first["options"])
        self.assertIn("取消", first["reply"])

        second = session.handle("流量包")
        self.assertFalse(second["ready"])
        self.assertEqual(second["missing_slots"], ["confirmation"])
        self.assertEqual(second["filled_slots"]["target"], "流量包")

        third = session.handle("确认")
        self.assertTrue(third["ready"])
        self.assertEqual(third["goals"], ["转人工"])

    def test_risky_action_target_slot_denied_resets(self) -> None:
        session = IntakeSession()
        session.handle("我要取消")
        result = session.handle("取消")
        self.assertFalse(result["ready"])
        self.assertEqual(result["intents"], [])
        self.assertEqual(result["missing_slots"], ["intent"])
        self.assertIn("已取消", result["reply"])

    def test_unknown_input_asks_for_intent(self) -> None:
        session = IntakeSession()
        result = session.handle("你好")
        self.assertFalse(result["ready"])
        self.assertEqual(result["missing_slots"], ["intent"])
        self.assertEqual(len(result["options"]), 5)
        self.assertIn("查话费", result["reply"])

    def test_new_intent_during_month_question_restarts(self) -> None:
        session = IntakeSession()
        session.handle("查流量")
        result = session.handle("查话费")
        self.assertTrue(result["ready"])
        self.assertEqual(result["goals"], ["查话费"])

    def test_option_label_can_be_sent_directly(self) -> None:
        session = IntakeSession()
        session.handle("帮我查一下")
        result = session.handle("2 查流量")
        self.assertFalse(result["ready"])
        self.assertEqual(result["missing_slots"], ["month"])

    def test_expected_fields_for_query(self) -> None:
        session = IntakeSession()
        result = session.handle("查话费")
        self.assertEqual(result["expected_fields"], ["话费余额"])


class BridgeIntakeEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), BridgeHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def post(self, path: str, payload: dict) -> tuple[int, dict]:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_intake_round_trip(self) -> None:
        status, first = self.post("/intake", {"text": "帮我查流量"})
        self.assertEqual(status, 200)
        self.assertTrue(first["intake_id"])
        self.assertFalse(first["ready"])
        self.assertEqual(first["missing_slots"], ["month"])

        status, second = self.post(
            "/intake",
            {"intake_id": first["intake_id"], "text": "当月"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(second["ready"])
        self.assertEqual(second["goals"], ["查流量"])

    def test_intake_requires_text(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.post("/intake", {"text": "  "})
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
