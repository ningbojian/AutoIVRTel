"""OpenAI-compatible LLM client with structured action output (stdlib only).

Defaults target Zhipu's free text model (GLM-4.7-Flash). Any OpenAI-compatible
endpoint works by setting LLM_BASE_URL / LLM_MODEL.
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .types import Action, ActionType, Event

SYSTEM_PROMPT = """你是电话 IVR 导航 Agent 的决策器。唯一目标：把通话导航到真人客服，然后交接给用户。

每一步你会收到当前电话里听到的内容和可选按键。只输出一个 JSON 对象，不要输出其他文字：
{"action": "wait|dtmf|speak|request_human|handoff|end_call", "value": "...", "reason": "..."}

规则：
- 菜单里出现"转人工/人工客服/客服/0"等选项时，优先选择转人工。
- 当前是语音导航（voice=true）时，用 speak 说出简短意图，例如"转人工"。
- 等待音乐、排队播报、接通提示时用 wait。
- 听到真人说话时用 handoff（系统通常会自动处理）。
- 连续多轮菜单重复或找不到目标时，用 request_human。
- 绝对不要选择需要输入密码、验证码、身份证号、卡号的选项；遇到身份核验用 handoff。
- value 只填按键数字（dtmf）或一句简短中文（speak）。"""

DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_MODEL = "glm-4.7-flash"


def load_env_file(path: Path | None = None) -> None:
    """Load simple KEY=VALUE pairs from .env without overriding real env vars."""
    if path is None:
        candidates = [
            Path.cwd() / ".env",
            Path(__file__).resolve().parents[1] / ".env",
        ]
        for candidate in candidates:
            if candidate.is_file():
                path = candidate
                break
        else:
            return
    path = Path(path)
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


@dataclass
class LLMConfig:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timeout: float = 20.0
    temperature: float = 0.2

    def __post_init__(self) -> None:
        if any(ord(char) > 127 for char in self.api_key):
            raise RuntimeError(
                "LLM_API_KEY 含非 ASCII 字符，请检查是否误填了中文占位符；"
                "请填入智谱控制台复制的纯 ASCII key。"
            )

    @classmethod
    def from_env(cls) -> "LLMConfig":
        load_env_file()
        api_key = (
            os.environ.get("LLM_API_KEY")
            or os.environ.get("ZAI_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        if not api_key:
            raise RuntimeError(
                "未配置 LLM_API_KEY（智谱 API Key，也兼容 ZAI_API_KEY / OPENAI_API_KEY）。"
                "请按 .env.example 设置环境变量。"
            )
        return cls(
            api_key=api_key,
            base_url=os.environ.get("LLM_BASE_URL")
            or os.environ.get("ZAI_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or DEFAULT_BASE_URL,
            model=os.environ.get("LLM_MODEL")
            or os.environ.get("ZAI_MODEL")
            or os.environ.get("OPENAI_MODEL")
            or DEFAULT_MODEL,
        )


def build_user_message(goal: str, event: Event, history: Sequence[Event]) -> str:
    lines = [f"目标：{goal}"]
    if history:
        lines.append("最近事件：")
        for previous in history:
            lines.append(f"- {previous.type.value}: {previous.text[:80]}")
    lines.append(f"当前事件：{event.type.value}")
    lines.append(f"播报内容：{event.text}")
    options = event.meta.get("options", [])
    if options:
        lines.append("可选按键：")
        for option in options:
            lines.append(f"- {option['digit']}: {option.get('label', '')}")
    if event.meta.get("voice"):
        lines.append("当前 IVR 支持语音输入（voice=true）。")
    lines.append("请输出一个 JSON 决策。")
    return "\n".join(lines)


def extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in LLM response")
    return json.loads(text[start : end + 1])


def parse_action(payload: dict) -> Action:
    action_value = payload.get("action")
    valid = {action.value for action in ActionType}
    if action_value not in valid:
        raise ValueError(f"invalid action: {action_value}")
    value = str(payload.get("value") or "")
    reason = str(payload.get("reason") or "llm")
    if action_value in ("dtmf", "speak") and not value:
        raise ValueError(f"{action_value} requires a non-empty value")
    return Action(ActionType(action_value), value=value, reason=reason)


class OpenAICompatibleClient:
    """Calls ``{base_url}/chat/completions`` and parses one JSON action."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    @classmethod
    def from_env(cls) -> "OpenAICompatibleClient":
        return cls(LLMConfig.from_env())

    def decide(self, goal: str, event: Event, history: Sequence[Event]) -> Action:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_message(goal, event, history)},
            ],
            "temperature": self.config.temperature,
            "max_tokens": 200,
        }
        request = urllib.request.Request(
            self.config.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body["choices"][0]["message"].get("content", "")
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return parse_action(extract_json(content))
