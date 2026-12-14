from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from agent.llm import (
    LLMConfig,
    OpenAICompatibleClient,
    build_user_message,
    extract_json,
    load_env_file,
    parse_action,
)
from agent.policy import LLMPolicy, RuleBasedPolicy, goal_action
from agent.types import (
    Action,
    ActionType,
    CallGoal,
    Event,
    EventType,
    GoalKind,
    build_goals,
    split_goal_texts,
)


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> bool:
        return False


def completion(content: str, finish_reason: str = "stop") -> dict:
    return {
        "choices": [
            {
                "message": {"content": content},
                "finish_reason": finish_reason,
            }
        ]
    }


class FakeClient:
    def __init__(self, action: Action | None = None, error: Exception | None = None) -> None:
        self.action = action
        self.error = error
        self.calls = 0
        self.goals: list[str] = []

    def decide(self, goal, event, history, goal_kind="handoff"):
        self.calls += 1
        self.goals.append(goal)
        if self.error is not None:
            raise self.error
        return self.action


class GoalTests(unittest.TestCase):
    def test_from_text_infers_query_goals(self) -> None:
        balance = CallGoal.from_text("查话费")
        self.assertEqual(balance.kind, GoalKind.QUERY)
        self.assertIn("话费", balance.keywords)
        self.assertEqual(CallGoal.from_text("转人工").kind, GoalKind.HANDOFF)
        self.assertEqual(CallGoal.from_text("随便聊聊", "query").kind, GoalKind.QUERY)
        points = CallGoal.from_text("查一下我的积分")
        self.assertEqual(points.kind, GoalKind.QUERY)
        self.assertIn("积分", points.keywords)
        self.assertEqual(CallGoal.from_text("办理套餐").kind, GoalKind.HANDOFF)

    def test_build_goals_splits_chain(self) -> None:
        self.assertEqual(
            split_goal_texts("查话费 → 转人工"), ["查话费", "转人工"]
        )
        self.assertEqual(
            split_goal_texts("查话费再查流量"), ["查话费", "查流量"]
        )
        goals = build_goals(["查话费", "转人工"])
        self.assertEqual([goal.kind for goal in goals], [GoalKind.QUERY, GoalKind.HANDOFF])
        with self.assertRaises(ValueError):
            build_goals("查话费 → 转人工", "query")
        with self.assertRaises(ValueError):
            build_goals(["转人工", "查话费"])

    def test_query_goal_prefers_self_service_over_human(self) -> None:
        policy = RuleBasedPolicy(goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，转人工请按0",
            {
                "options": [
                    {"digit": "0", "label": "转人工"},
                    {"digit": "1", "label": "话费查询"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")
        self.assertIn("query option", action.reason)

    def test_answer_meta_reports_goal(self) -> None:
        goal = CallGoal.from_text("查话费")
        text = "您当前话费余额为 58.30 元"
        event = Event(
            EventType.PROMPT,
            text,
            {"goal_reached": True, "answer": text},
        )
        action = goal_action(event, goal)
        self.assertIsNotNone(action)
        self.assertEqual(action.type, ActionType.REPORT)
        self.assertIn("58.30", action.value)

    def test_verification_takes_precedence_over_answer(self) -> None:
        goal = CallGoal.from_text("查话费")
        event = Event(
            EventType.PROMPT,
            "请输入身份证号后四位",
            {"verification": True, "goal_reached": True, "answer": "x"},
        )
        self.assertIsNone(goal_action(event, goal))

    def test_handoff_goal_ignores_answer_meta(self) -> None:
        goal = CallGoal.from_text("转人工")
        event = Event(
            EventType.PROMPT,
            "您当前话费余额为 58.30 元",
            {"goal_reached": True},
        )
        self.assertIsNone(goal_action(event, goal))

    def test_set_goal_switches_active_query(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "2", "llm"))
        policy = LLMPolicy(client, goal="查话费")
        policy.set_goal(CallGoal.from_text("查流量"))
        event = Event(
            EventType.PROMPT,
            "业务查询请按1，业务办理请按2",
            {
                "options": [
                    {"digit": "1", "label": "业务查询"},
                    {"digit": "2", "label": "业务办理"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "2")
        self.assertEqual(client.calls, 1)
        self.assertEqual(client.goals, ["查流量"])

    def test_llm_policy_reports_answer_without_llm(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client, goal="查话费")
        action = policy.decide(
            Event(
                EventType.PROMPT,
                "您当前话费余额为 58.30 元",
                {"goal_reached": True},
            ),
            [],
        )
        self.assertEqual(action.type, ActionType.REPORT)
        self.assertEqual(client.calls, 0)

    def test_llm_policy_rejects_human_choice_for_query_goal(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "0", "llm"))
        policy = LLMPolicy(client, goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，转人工请按0",
            {
                "options": [
                    {"digit": "0", "label": "转人工"},
                    {"digit": "1", "label": "话费查询"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")

    def test_llm_policy_does_not_abandon_query_early(self) -> None:
        client = FakeClient(action=Action(ActionType.REQUEST_HUMAN, reason="llm"))
        policy = LLMPolicy(client, goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，转人工请按0",
            {
                "options": [
                    {"digit": "0", "label": "转人工"},
                    {"digit": "1", "label": "话费查询"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")

    def test_llm_policy_uses_menu_order_without_query_signal(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "3", "llm"))
        policy = LLMPolicy(client, goal="查账单")
        event = Event(
            EventType.PROMPT,
            "个人业务请选择：信用卡请按1，储蓄卡请按2，贷款请按3",
            {
                "options": [
                    {"digit": "1", "label": "信用卡"},
                    {"digit": "2", "label": "储蓄卡"},
                    {"digit": "3", "label": "贷款"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")

    def test_llm_policy_prefers_specific_query_option(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "1", "llm"))
        policy = LLMPolicy(client, goal="查套餐")
        event = Event(
            EventType.PROMPT,
            "话费流量查询请按1，套餐查询请按2",
            {
                "options": [
                    {"digit": "1", "label": "话费流量查询"},
                    {"digit": "2", "label": "套餐查询"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "2")

    def test_llm_message_includes_goal_kind(self) -> None:
        event = Event(
            EventType.PROMPT,
            "请选择",
            {"options": [{"digit": "1", "label": "话费查询"}]},
        )
        message = build_user_message("查话费", event, [], "query")
        self.assertIn("目标类型：query", message)
        self.assertIn("不要提前转人工", message)


class LLMPolicyTests(unittest.TestCase):
    def test_menu_uses_llm_action(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "2", "llm"))
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "请选择服务",
            {"options": [{"digit": "1", "label": "查询"}, {"digit": "2", "label": "办理"}]},
        )
        action = policy.decide(event, [])
        self.assertEqual(action, Action(ActionType.DTMF, "2", "llm"))
        self.assertEqual(client.calls, 1)

    def test_non_menu_events_skip_llm(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client)
        self.assertEqual(
            policy.decide(Event(EventType.HOLD_MUSIC, "hold"), []).type, ActionType.WAIT
        )
        self.assertEqual(
            policy.decide(Event(EventType.HUMAN, "您好"), []).type, ActionType.HANDOFF
        )
        self.assertEqual(client.calls, 0)

    def test_verification_skips_llm(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client)
        event = Event(
            EventType.PROMPT,
            "请输入您的身份证号后四位",
            {"verification": True},
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.HANDOFF)
        self.assertIn("verification", action.reason)
        self.assertEqual(client.calls, 0)

    def test_fallback_on_client_error(self) -> None:
        client = FakeClient(error=RuntimeError("boom"))
        policy = LLMPolicy(client, goal="转人工", fallback=RuleBasedPolicy(goal="转人工"))
        event = Event(
            EventType.PROMPT,
            "请按1继续",
            {"options": [{"digit": "1", "label": "继续"}]},
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")

    def test_repeat_guard_requests_human(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "1", "llm"))
        policy = LLMPolicy(client, max_repeats=2)
        event = Event(
            EventType.PROMPT,
            "请按1继续",
            {"options": [{"digit": "1", "label": "继续"}]},
        )
        policy.decide(event, [])
        policy.decide(event, [])
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.REQUEST_HUMAN)

    def test_hallucinated_digit_falls_back_to_rules(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "9", "llm"))
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "请选择服务",
            {
                "options": [
                    {"digit": "1", "label": "查询"},
                    {"digit": "0", "label": "转人工"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "0")

    def test_handoff_goal_prefers_direct_human_option(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "1", "llm"))
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，转人工请按0",
            {
                "options": [
                    {"digit": "1", "label": "话费查询"},
                    {"digit": "0", "label": "转人工"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "0")

    def test_llm_cannot_end_or_report_by_itself(self) -> None:
        event = Event(
            EventType.PROMPT,
            "请按1继续",
            {"options": [{"digit": "1", "label": "继续"}]},
        )
        for action_type in (
            ActionType.REPORT,
            ActionType.HANDOFF,
            ActionType.END_CALL,
        ):
            client = FakeClient(action=Action(action_type, "x", "llm"))
            policy = LLMPolicy(client, goal="转人工")
            action = policy.decide(event, [])
            self.assertEqual(action.type, ActionType.DTMF)
            self.assertEqual(action.value, "1")

    def test_speak_on_keypad_menu_maps_to_option(self) -> None:
        client = FakeClient(action=Action(ActionType.SPEAK, "办理", "llm"))
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "请选择服务",
            {
                "options": [
                    {"digit": "1", "label": "查询"},
                    {"digit": "2", "label": "办理"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "2")
        self.assertIn("mapped", action.reason)
        self.assertEqual(client.calls, 1)

    def test_speak_kept_on_voice_menu(self) -> None:
        expected = Action(ActionType.SPEAK, "转人工", "llm")
        client = FakeClient(action=expected)
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "请直接说出您要办理的业务，或按0转人工",
            {"voice": True, "options": [{"digit": "0", "label": "转人工"}]},
        )
        self.assertEqual(policy.decide(event, []), expected)


class LatencyFastPathTests(unittest.TestCase):
    def test_clear_query_menu_skips_llm(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client, goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，转人工请按0",
            {
                "options": [
                    {"digit": "1", "label": "话费查询"},
                    {"digit": "0", "label": "转人工"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")
        self.assertEqual(client.calls, 0)
        self.assertEqual(policy.last_decision_source, "rule")

    def test_clear_handoff_menu_skips_llm(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "查询请按1，转人工请按0",
            {
                "options": [
                    {"digit": "1", "label": "查询"},
                    {"digit": "0", "label": "转人工"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "0")
        self.assertEqual(client.calls, 0)
        self.assertEqual(policy.last_decision_source, "rule")

    def test_ambiguous_query_menu_uses_llm(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "2", "llm"))
        policy = LLMPolicy(client, goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，话费充值请按2",
            {
                "options": [
                    {"digit": "1", "label": "话费查询"},
                    {"digit": "2", "label": "话费充值"},
                ]
            },
        )
        action = policy.decide(event, [])
        self.assertEqual(action.value, "2")
        self.assertEqual(client.calls, 1)
        self.assertEqual(policy.last_decision_source, "llm")

    def test_repeated_menu_llm_decision_is_cached(self) -> None:
        client = FakeClient(action=Action(ActionType.DTMF, "2", "llm"))
        policy = LLMPolicy(client, goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，话费充值请按2",
            {
                "options": [
                    {"digit": "1", "label": "话费查询"},
                    {"digit": "2", "label": "话费充值"},
                ]
            },
        )
        first = policy.decide(event, [])
        second = policy.decide(event, [])
        self.assertEqual(first, second)
        self.assertEqual(client.calls, 1)
        self.assertEqual(policy.last_decision_source, "cache")

    def test_shared_cache_survives_new_policy_instance(self) -> None:
        shared: dict = {}
        client = FakeClient(action=Action(ActionType.DTMF, "2", "llm"))
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，话费充值请按2",
            {
                "options": [
                    {"digit": "1", "label": "话费查询"},
                    {"digit": "2", "label": "话费充值"},
                ]
            },
        )
        first = LLMPolicy(client, goal="查话费", cache=shared).decide(event, [])
        second = LLMPolicy(client, goal="查话费", cache=shared).decide(event, [])
        self.assertEqual(first, second)
        self.assertEqual(client.calls, 1)

    def test_hold_prompt_waits_without_llm(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client, goal="转人工")
        action = policy.decide(
            Event(EventType.PROMPT, "正在为您转接人工客服，请稍候。"), []
        )
        self.assertEqual(action.type, ActionType.WAIT)
        self.assertEqual(client.calls, 0)
        self.assertEqual(policy.last_decision_source, "deterministic")

    def test_menu_prompt_with_hold_words_still_uses_options(self) -> None:
        client = FakeClient(error=AssertionError("LLM must not be called"))
        policy = LLMPolicy(client, goal="查话费")
        event = Event(
            EventType.PROMPT,
            "话费查询请按1，请稍候。",
            {"options": [{"digit": "1", "label": "话费查询"}]},
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")

    def test_llm_timeout_falls_back_to_rules(self) -> None:
        client = FakeClient(error=TimeoutError("budget exceeded"))
        policy = LLMPolicy(client, goal="转人工")
        event = Event(
            EventType.PROMPT,
            "请按1继续",
            {"options": [{"digit": "1", "label": "继续"}]},
        )
        action = policy.decide(event, [])
        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "1")
        self.assertEqual(client.calls, 1)
        self.assertEqual(policy.last_decision_source, "fallback")


class ClientFallbackTests(unittest.TestCase):
    def test_429_falls_back_to_next_model(self) -> None:
        client = OpenAICompatibleClient(
            LLMConfig(
                api_key="test-key",
                model="model-a",
                fallback_models=("model-b",),
            )
        )
        event = Event(
            EventType.PROMPT,
            "转人工请按0",
            {"options": [{"digit": "0", "label": "转人工"}]},
        )
        seen: list[str] = []

        def fake_urlopen(request, timeout=0):
            payload = json.loads(request.data.decode("utf-8"))
            seen.append(payload["model"])
            if payload["model"] == "model-a":
                raise urllib.error.HTTPError(
                    request.full_url,
                    429,
                    "Too Many Requests",
                    None,
                    io.BytesIO(b'{"error":{"code":"1305"}}'),
                )
            return FakeResponse(
                completion('{"action":"dtmf","value":"0","reason":"human"}')
            )

        with patch("agent.llm.urllib.request.urlopen", side_effect=fake_urlopen):
            action = client.decide("转人工", event, [])
            second = client.decide("转人工", event, [])

        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(action.value, "0")
        self.assertEqual(second.type, ActionType.DTMF)
        self.assertEqual(client.last_model, "model-b")
        self.assertEqual(seen, ["model-a", "model-b", "model-b"])

    def test_truncated_response_retries_with_larger_budget(self) -> None:
        client = OpenAICompatibleClient(
            LLMConfig(
                api_key="test-key",
                model="model-a",
                fallback_models=(),
                max_tokens=100,
            )
        )
        event = Event(
            EventType.PROMPT,
            "转人工请按0",
            {"options": [{"digit": "0", "label": "转人工"}]},
        )
        budgets: list[int] = []

        def fake_urlopen(request, timeout=0):
            payload = json.loads(request.data.decode("utf-8"))
            budgets.append(payload["max_tokens"])
            if len(budgets) == 1:
                return FakeResponse(completion('{"action":"dtmf"', "length"))
            return FakeResponse(
                completion('{"action":"dtmf","value":"0","reason":"human"}')
            )

        with patch("agent.llm.urllib.request.urlopen", side_effect=fake_urlopen):
            action = client.decide("转人工", event, [])

        self.assertEqual(action.type, ActionType.DTMF)
        self.assertEqual(budgets, [100, 200])

    def test_slow_llm_is_aborted_at_total_timeout(self) -> None:
        client = OpenAICompatibleClient(
            LLMConfig(
                api_key="test-key",
                model="model-a",
                fallback_models=(),
                timeout=0.5,
                total_timeout=0.15,
            )
        )
        event = Event(
            EventType.PROMPT,
            "请选择",
            {"options": [{"digit": "1", "label": "业务查询"}]},
        )

        def slow_urlopen(request, timeout=0):
            time.sleep(1.0)
            return FakeResponse(
                completion('{"action":"dtmf","value":"1","reason":"slow"}')
            )

        start = time.monotonic()
        with patch("agent.llm.urllib.request.urlopen", side_effect=slow_urlopen):
            with self.assertRaises(TimeoutError):
                client.decide("查话费", event, [])
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 0.6)


class ParsingTests(unittest.TestCase):
    def test_config_defaults_to_zhipu(self) -> None:
        with patch("agent.llm.load_env_file"), patch.dict(
            os.environ, {"LLM_API_KEY": "test-key"}, clear=True
        ):
            config = LLMConfig.from_env()
        self.assertEqual(config.base_url, "https://open.bigmodel.cn/api/paas/v4")
        self.assertEqual(config.model, "glm-4.7-flash")
        self.assertEqual(config.max_tokens, 1200)
        self.assertEqual(config.timeout, 2.5)
        self.assertEqual(config.total_timeout, 3.0)
        self.assertEqual(
            config.fallback_models, ("glm-4.5-flash", "glm-4-flash-250414")
        )

    def test_config_reads_llm_timeouts(self) -> None:
        with patch("agent.llm.load_env_file"), patch.dict(
            os.environ,
            {
                "LLM_API_KEY": "test-key",
                "LLM_TIMEOUT": "1.5",
                "LLM_TOTAL_TIMEOUT": "2.0",
            },
            clear=True,
        ):
            config = LLMConfig.from_env()
        self.assertEqual(config.timeout, 1.5)
        self.assertEqual(config.total_timeout, 2.0)

    def test_config_requires_key(self) -> None:
        with patch("agent.llm.load_env_file"), patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                LLMConfig.from_env()

    def test_config_rejects_non_ascii_key(self) -> None:
        with self.assertRaises(RuntimeError):
            LLMConfig(api_key="你的key")

    def test_load_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "LLM_API_KEY=test-key\nLLM_MODEL=glm-test\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {}, clear=True):
                load_env_file(env_file)
                self.assertEqual(os.environ["LLM_API_KEY"], "test-key")
                with patch("agent.llm.load_env_file"):
                    config = LLMConfig.from_env()
        self.assertEqual(config.api_key, "test-key")
        self.assertEqual(config.model, "glm-test")

    def test_extract_json_fenced(self) -> None:
        payload = extract_json('```json\n{"action":"dtmf","value":"0"}\n```')
        self.assertEqual(payload["action"], "dtmf")

    def test_parse_action_invalid_action(self) -> None:
        with self.assertRaises(ValueError):
            parse_action({"action": "fly"})

    def test_parse_action_requires_value(self) -> None:
        with self.assertRaises(ValueError):
            parse_action({"action": "dtmf"})

    def test_parse_action_ok(self) -> None:
        action = parse_action({"action": "speak", "value": "转人工", "reason": "voice"})
        self.assertEqual(action, Action(ActionType.SPEAK, "转人工", "voice"))


if __name__ == "__main__":
    unittest.main()
