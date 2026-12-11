from __future__ import annotations

import unittest

from agent.bridge import BridgeSession, event_from_payload
from agent.text_understanding import extract_answer, is_voice_prompt, parse_menu_options
from agent.types import CallGoal


class MenuParserTests(unittest.TestCase):
    def test_label_before_key(self) -> None:
        options = parse_menu_options("话费查询请按1，流量查询请按2，转人工请按0。")
        self.assertEqual([item["digit"] for item in options], ["1", "2", "0"])
        self.assertEqual(options[0]["label"], "话费查询")
        self.assertEqual(options[2]["label"], "转人工")

    def test_key_before_label(self) -> None:
        options = parse_menu_options("按1查询话费，按2查询流量，按0转人工")
        self.assertEqual([item["digit"] for item in options], ["1", "2", "0"])
        self.assertEqual(options[0]["label"], "查询话费")

    def test_list_style(self) -> None:
        options = parse_menu_options("1、话费查询 2、流量查询 0、人工服务")
        self.assertEqual([item["digit"] for item in options], ["1", "2", "0"])
        self.assertEqual(options[2]["label"], "人工服务")

    def test_ignores_plain_phone_numbers(self) -> None:
        self.assertEqual(parse_menu_options("欢迎致电10086，人工服务请按0"), [
            {"digit": "0", "label": "人工服务"},
        ])

    def test_ignores_prices(self) -> None:
        options = parse_menu_options("话费查询请按1，市话0.2元每分钟")
        self.assertEqual([item["label"] for item in options], ["话费查询"])

    def test_voice_prompt(self) -> None:
        self.assertTrue(is_voice_prompt("请说出您要办理的业务"))
        self.assertFalse(is_voice_prompt("话费查询请按1"))

    def test_bridge_attaches_parsed_options(self) -> None:
        event = event_from_payload(
            {"type": "prompt", "text": "话费查询请按1，转人工请按0"}
        )
        self.assertEqual(
            [item["digit"] for item in event.meta["options"]], ["1", "0"]
        )


class AnswerExtractionTests(unittest.TestCase):
    def test_balance_answer(self) -> None:
        goal = CallGoal.from_text("查话费")
        answer = extract_answer("您当前话费余额为58.30元，查询流量请按2", goal)
        self.assertEqual(answer, "您当前话费余额为58.30元")

    def test_data_answer(self) -> None:
        goal = CallGoal.from_text("查流量")
        answer = extract_answer("您本月剩余流量为12.5GB。", goal)
        self.assertEqual(answer, "您本月剩余流量为12.5GB")

    def test_plan_answer(self) -> None:
        goal = CallGoal.from_text("查套餐")
        answer = extract_answer("您的套餐包含500分钟通话和20GB流量", goal)
        self.assertIn("500分钟", answer)

    def test_menu_is_not_an_answer(self) -> None:
        goal = CallGoal.from_text("查话费")
        self.assertEqual(extract_answer("话费查询请按1，转人工请按0", goal), "")

    def test_answer_for_other_goal_is_ignored(self) -> None:
        goal = CallGoal.from_text("查流量")
        self.assertEqual(extract_answer("您当前话费余额为58.30元", goal), "")

    def test_handoff_goal_never_extracts(self) -> None:
        goal = CallGoal.from_text("转人工")
        self.assertEqual(extract_answer("人工坐席余额为58.30元", goal), "")


class FreeTextCallTests(unittest.TestCase):
    def test_query_chain_from_recognized_text_only(self) -> None:
        """The Android executor sends text without options/answer metadata."""
        bridge = BridgeSession(goals=["查话费", "转人工"])
        first = bridge.push(
            {"type": "prompt", "text": "话费查询请按1，流量查询请按2，转人工请按0"}
        )
        self.assertEqual(first["action"]["type"], "dtmf")
        self.assertEqual(first["action"]["value"], "1")

        second = bridge.push(
            {"type": "prompt", "text": "您当前话费余额为58.30元"}
        )
        self.assertEqual(second["action"]["type"], "report")
        self.assertFalse(second["done"])
        self.assertEqual(second["progress"]["active_goal"], "转人工")
        self.assertIn("58.30", second["progress"]["result"])

        third = bridge.push({"type": "prompt", "text": "转人工请按0"})
        self.assertEqual(third["action"]["value"], "0")

        human = bridge.push({"type": "human", "text": "您好，客服为您服务"})
        self.assertEqual(human["action"]["type"], "handoff")
        self.assertTrue(human["done"])
        self.assertEqual(human["summary"]["outcome"], "goal_reached")
        self.assertIn("已到达真人客服", human["summary"]["summary"])


if __name__ == "__main__":
    unittest.main()
