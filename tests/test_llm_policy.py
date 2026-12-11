from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.llm import LLMConfig, extract_json, load_env_file, parse_action
from agent.policy import LLMPolicy, RuleBasedPolicy
from agent.types import Action, ActionType, Event, EventType


class FakeClient:
    def __init__(self, action: Action | None = None, error: Exception | None = None) -> None:
        self.action = action
        self.error = error
        self.calls = 0

    def decide(self, goal, event, history):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.action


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


class ParsingTests(unittest.TestCase):
    def test_config_defaults_to_zhipu(self) -> None:
        with patch("agent.llm.load_env_file"), patch.dict(
            os.environ, {"LLM_API_KEY": "test-key"}, clear=True
        ):
            config = LLMConfig.from_env()
        self.assertEqual(config.base_url, "https://open.bigmodel.cn/api/paas/v4")
        self.assertEqual(config.model, "glm-4.7-flash")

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
