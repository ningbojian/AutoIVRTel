"""OpenAI-compatible LLM client with structured action output (stdlib only).

Defaults target Zhipu's free text model (GLM-4.7-Flash). Any OpenAI-compatible
endpoint works by setting LLM_BASE_URL / LLM_MODEL.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .types import Action, ActionType, Event

SYSTEM_PROMPT = """你是电话 IVR 导航 Agent 的决策器。目标：完成用户委托的目标，不一定是转人工。

每一步你会收到当前电话里听到的内容、目标类型和可选按键。只输出一个 JSON 对象，不要输出其他文字、解释、思考过程或 Markdown：
{"action": "wait|dtmf|speak|request_human|handoff|end_call", "value": "...", "reason": "..."}

规则：
- 目标类型为 handoff（转人工）时，菜单里出现"转人工/人工客服/客服/0"等选项，优先选择人工。
- 目标类型为 query（查话费/流量/套餐/账单等）时，优先选择对应的自助查询入口，不要提前转人工；找不到入口、菜单重复或必须人工处理时才 request_human。
- 当前事件给出可选按键（options 非空）且 voice 不为 true 时，必须用 dtmf 选择 options 中的一个 digit，不要用 speak。
- 当前是语音导航（voice=true）时，可以用 speak 说出简短目标，例如"查话费"或"转人工"；如果同时给出了明确按键，也可以按该键。
- 等待音乐、排队播报、接通提示时用 wait。
- 听到真人说话时用 handoff（系统通常会自动处理）。
- 连续多轮菜单重复或找不到目标时，用 request_human。
- 绝对不要选择需要输入密码、验证码、身份证号、卡号的选项；遇到身份核验用 handoff。
- value 只填按键数字（dtmf）或一句简短中文（speak）。"""

DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_MODEL = "glm-4.7-flash"
DEFAULT_FALLBACK_MODELS = ("glm-4.5-flash", "glm-4-flash-250414")
DEFAULT_MAX_TOKENS = 1200
# Real-time IVR calls cannot wait for a slow reasoning model: cap one HTTP
# request and the whole decision (including model fallbacks) with a deadline.
DEFAULT_TIMEOUT = 2.5
DEFAULT_TOTAL_TIMEOUT = 3.0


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
    timeout: float = DEFAULT_TIMEOUT
    total_timeout: float = DEFAULT_TOTAL_TIMEOUT
    temperature: float = 0.2
    max_tokens: int = DEFAULT_MAX_TOKENS
    fallback_models: tuple[str, ...] = DEFAULT_FALLBACK_MODELS

    def __post_init__(self) -> None:
        if any(ord(char) > 127 for char in self.api_key):
            raise RuntimeError(
                "LLM_API_KEY 含非 ASCII 字符，请检查是否误填了中文占位符；"
                "请填入智谱控制台复制的纯 ASCII key。"
            )
        if self.max_tokens <= 0:
            raise ValueError("LLM_MAX_TOKENS 必须是正整数")
        if self.timeout <= 0 or self.total_timeout <= 0:
            raise ValueError("LLM_TIMEOUT 和 LLM_TOTAL_TIMEOUT 必须是正数")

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
        fallback_raw = os.environ.get("LLM_FALLBACK_MODELS", "")
        fallback_models = (
            tuple(model.strip() for model in fallback_raw.split(",") if model.strip())
            if fallback_raw
            else DEFAULT_FALLBACK_MODELS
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
            timeout=float(os.environ.get("LLM_TIMEOUT") or DEFAULT_TIMEOUT),
            total_timeout=float(
                os.environ.get("LLM_TOTAL_TIMEOUT") or DEFAULT_TOTAL_TIMEOUT
            ),
            max_tokens=int(
                os.environ.get("LLM_MAX_TOKENS") or DEFAULT_MAX_TOKENS
            ),
            fallback_models=fallback_models,
        )


def build_user_message(
    goal: str,
    event: Event,
    history: Sequence[Event],
    goal_kind: str = "handoff",
) -> str:
    lines = [f"目标：{goal}", f"目标类型：{goal_kind}"]
    if goal_kind == "query":
        lines.append("这是查询类目标：优先自助查询入口，不要提前转人工。")
    else:
        lines.append("这是转人工目标：优先人工/客服入口。")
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


def _run_with_deadline(func, timeout: float):
    """Run ``func`` in a daemon thread and give up after ``timeout`` seconds."""
    outcome: dict = {}

    def worker() -> None:
        try:
            outcome["value"] = func()
        except BaseException as exc:  # re-raised in the caller thread
            outcome["error"] = exc

    thread = threading.Thread(target=worker, name="autivrtel-llm", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError(f"LLM 决策超过实时预算 {timeout:.1f}s")
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


class OpenAICompatibleClient:
    """Calls ``{base_url}/chat/completions`` and parses one JSON action.

    Free models are often rate-limited or return a truncated answer when the
    reasoning budget is too small, so the client walks a model fallback list
    and retries once with a larger token budget. One decision is still capped
    by ``total_timeout`` as a hard wall-clock deadline; slower models are
    abandoned so the caller can fall back to deterministic rules.
    """

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self.last_model: str | None = None
        self.last_error: Exception | None = None

    @classmethod
    def from_env(cls) -> "OpenAICompatibleClient":
        return cls(LLMConfig.from_env())

    def model_candidates(self) -> list[str]:
        models = [self.last_model, self.config.model, *self.config.fallback_models]
        return list(dict.fromkeys(model for model in models if model))

    def decide(
        self,
        goal: str,
        event: Event,
        history: Sequence[Event],
        goal_kind: str = "handoff",
    ) -> Action:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_user_message(goal, event, history, goal_kind),
            },
        ]
        return _run_with_deadline(
            lambda: self._decide_within_budget(messages),
            self.config.total_timeout,
        )

    def _decide_within_budget(self, messages: list[dict]) -> Action:
        deadline = time.monotonic() + self.config.total_timeout
        failures: list[str] = []
        for model in self.model_candidates():
            if deadline - time.monotonic() <= 0.05:
                failures.append("deadline exceeded before next model")
                break
            try:
                action = self._decide_with_model(model, messages, deadline)
            except urllib.error.HTTPError as exc:
                detail = self._http_detail(exc)
                failures.append(f"{model}: HTTP {exc.code} {detail}".strip())
                if exc.code in (401, 403):
                    raise RuntimeError(
                        f"LLM 认证失败（{model}）：HTTP {exc.code}。请检查 LLM_API_KEY。"
                    ) from exc
                continue
            except Exception as exc:
                failures.append(f"{model}: {type(exc).__name__}: {exc}")
                continue
            self.last_model = model
            self.last_error = None
            return action
        self.last_error = RuntimeError("; ".join(failures) or "no model available")
        raise self.last_error

    def _decide_with_model(
        self, model: str, messages: list[dict], deadline: float
    ) -> Action:
        max_tokens = self.config.max_tokens
        for attempt in (0, 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                raise TimeoutError("no time left for model call")
            timeout = min(self.config.timeout, remaining)
            body = self._post_with_json_fallback(model, messages, max_tokens, timeout)
            choice = (body.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            content = self._message_content(message)
            try:
                return parse_action(extract_json(content))
            except (ValueError, json.JSONDecodeError):
                if choice.get("finish_reason") == "length" and attempt == 0:
                    max_tokens = min(max_tokens * 2, 4000)
                    continue
                raise
        raise ValueError("LLM response truncated")

    def _post_with_json_fallback(
        self,
        model: str,
        messages: list[dict],
        max_tokens: int,
        timeout: float,
    ) -> dict:
        try:
            return self._post(model, messages, max_tokens, json_mode=True, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code != 400:
                raise
            # Some OpenAI-compatible endpoints do not support response_format.
            return self._post(model, messages, max_tokens, json_mode=False, timeout=timeout)

    def _post(
        self,
        model: str,
        messages: list[dict],
        max_tokens: int,
        json_mode: bool,
        timeout: float,
    ) -> dict:
        payload = {
            "model": model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(
            self.config.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    @staticmethod
    def _message_content(message: dict) -> str:
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        content = str(content)
        if content.strip():
            return content
        # Reasoning models may leave content empty and put everything in
        # reasoning_content; try it as a last resort.
        return str(message.get("reasoning_content") or "")

    @staticmethod
    def _http_detail(exc: urllib.error.HTTPError) -> str:
        try:
            body = exc.read().decode("utf-8", errors="ignore")
        except Exception:
            body = ""
        return " ".join(body.split())[:200]
