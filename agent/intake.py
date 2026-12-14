"""Conversational intake: turn a natural-language request into call goals.

The executor (or a voice assistant UI) sends user utterances here before a
call starts. This module tracks a small dialogue state: which intents were
recognized, which slots are still missing, and whether a high-risk action
needs explicit confirmation. The output is a reply to speak/show plus the
ordered goals passed to the bridge when the user is ready to call.
"""
from __future__ import annotations

import re

_ACTION_VERBS = (
    "取消",
    "退订",
    "变更",
    "修改",
    "更改",
    "办理",
    "开通",
    "投诉",
    "挂失",
    "升级",
    "充值",
    "转账",
    "支付",
)
_QUERY_SPECS = (
    {
        "key": "balance",
        "label": "查话费",
        "keywords": ("话费", "余额", "欠费"),
        "expected": "话费余额",
    },
    {
        "key": "data",
        "label": "查流量",
        "keywords": ("流量", "上网", "数据"),
        "expected": "剩余流量",
    },
    {
        "key": "plan",
        "label": "查套餐",
        "keywords": ("套餐", "资费"),
        "expected": "套餐资费",
    },
    {
        "key": "bill",
        "label": "查账单",
        "keywords": ("账单", "消费明细", "明细"),
        "expected": "账单金额",
    },
)
_SPEC_BY_KEY = {spec["key"]: spec for spec in _QUERY_SPECS}
_HANDOFF_KEYWORDS = ("转人工", "人工客服", "人工", "真人", "客服")
_MONTH_SLOT_KEYS = ("data", "bill")
_TARGET_OPTIONS = ("套餐", "流量包", "增值业务")
_DEFAULT_OPTIONS = (
    ("查话费", "查话费"),
    ("查流量", "查流量"),
    ("查套餐", "查套餐"),
    ("查账单", "查账单"),
    ("转人工", "转人工"),
)
_CONFIRM_OPTIONS = (("确认", "确认"), ("取消", "取消"))
_MONTH_OPTIONS = (("当月", "当月"), ("上月", "上月"))
_CONFIRM_WORDS = (
    "确认",
    "确定",
    "是的",
    "是",
    "对",
    "好",
    "好的",
    "继续",
    "可以",
    "行",
    "嗯",
    "没问题",
    "yes",
    "y",
    "ok",
)
_DENY_WORDS = (
    "取消",
    "不",
    "不用",
    "不用了",
    "算了",
    "否",
    "不要",
    "不办了",
    "不了",
    "放弃",
    "no",
    "n",
)
_CN_DIGITS = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5"}
_TARGET_FILLERS = ("我的", "一下", "这个", "那个", "了", "吧")
_TARGET_EMPTY = ("", "业务", "东西", "一下", "这个", "那个")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").strip().strip("。.!！?？:："))


class IntakeSession:
    """One user's task-intake dialogue; call :meth:`handle` per utterance."""

    def __init__(self) -> None:
        self.query_keys: list[str] = []
        self.wants_handoff = False
        self.action: dict | None = None
        self.awaiting_confirmation = False
        self.slots: dict[str, str] = {}
        self.pending_slot: str | None = None
        self.pending_options: list[dict] = []

    # Public API -----------------------------------------------------------

    def handle(self, text: str) -> dict:
        clean = (text or "").strip()
        if self.awaiting_confirmation:
            return self._handle_confirmation(clean)
        if self.pending_slot == "month":
            return self._handle_month(clean)
        if self.pending_slot == "intent":
            return self._handle_intent_choice(clean)
        if self.pending_slot == "target":
            return self._handle_target(clean)
        return self._apply_request(clean)

    # Request parsing ------------------------------------------------------

    def _apply_request(self, text: str) -> dict:
        parsed = self._parse_request(text)
        if parsed is None:
            hint = "好的，您想查哪一项？" if ("查" in text or "多少" in text) else "您好，请告诉我要办的事："
            return self._ask_intent(hint)
        self._reset_state()
        if "action" in parsed:
            self.action = parsed["action"]
            if not self.action.get("target"):
                return self._ask_target()
            return self._ask_confirmation()
        self.query_keys = parsed["queries"]
        self.wants_handoff = parsed["handoff"]
        if any(key in _MONTH_SLOT_KEYS for key in self.query_keys):
            month = self._parse_month(text)
            if month is None:
                return self._ask_month()
            self.slots["month"] = month
        return self._finish_queries()

    def _parse_request(self, text: str) -> dict | None:
        action = self._parse_action(text)
        if action is not None:
            return {"action": action}
        queries = self._detect_queries(text)
        handoff = any(keyword in text for keyword in _HANDOFF_KEYWORDS)
        if not queries and not handoff:
            return None
        return {
            "queries": queries,
            "handoff": handoff,
            "month": self._parse_month(text),
        }

    def _parse_action(self, text: str) -> dict | None:
        for verb in _ACTION_VERBS:
            index = text.find(verb)
            if index >= 0:
                target = self._clean_target(text[index + len(verb) :])
                return {"verb": verb, "target": target}
        return None

    def _detect_queries(self, text: str) -> list[str]:
        bill = any(keyword in text for keyword in ("账单", "消费明细", "明细"))
        balance_text = text
        if bill and "话费账单" in balance_text:
            balance_text = balance_text.replace("话费账单", "")
        data_text = text.replace("流量套餐", "套餐")
        found: list[tuple[int, str]] = []
        for spec in _QUERY_SPECS:
            key = spec["key"]
            source = balance_text if key == "balance" else (
                data_text if key == "data" else text
            )
            index = self._first_index(source, spec["keywords"])
            if index is not None:
                found.append((index, key))
        found.sort()
        return [key for _, key in found]

    @staticmethod
    def _first_index(text: str, keywords: tuple[str, ...]) -> int | None:
        positions = [text.find(keyword) for keyword in keywords]
        positions = [position for position in positions if position >= 0]
        return min(positions) if positions else None

    def _clean_target(self, text: str) -> str:
        value = (text or "").strip(" ，,。.!！?？:：；;")
        changed = True
        while changed and value:
            changed = False
            for filler in _TARGET_FILLERS:
                if value.startswith(filler):
                    value = value[len(filler) :].strip(" ，,。.!！?？:：；;")
                    changed = True
        for suffix in ("吧", "了", "啊", "呢"):
            if value.endswith(suffix) and len(value) > len(suffix):
                value = value[: -len(suffix)].strip()
        return "" if value in _TARGET_EMPTY else value

    @staticmethod
    def _parse_month(text: str) -> str | None:
        if re.search(r"上个月|上月", text):
            return "上月"
        if re.search(r"这个月|本月|当月|这月", text):
            return "当月"
        match = re.search(r"(\d{1,2})\s*月", text)
        if match:
            month = int(match.group(1))
            if 1 <= month <= 12:
                return f"{month}月"
        return None

    # Dialogue branches ----------------------------------------------------

    def _handle_intent_choice(self, text: str) -> dict:
        choice = self._resolve_option(text)
        return self._apply_request(choice if choice is not None else text)

    def _handle_month(self, text: str) -> dict:
        month = self._resolve_month(text)
        if month is not None:
            self.slots["month"] = month
            self.pending_slot = None
            self.pending_options = []
            return self._finish_queries()
        if _normalize(text) in _DENY_WORDS:
            self._reset_state()
            return self._ask_intent("好的，已取消，不会拨打电话。您还可以告诉我其他要办的事：")
        if self._parse_request(text) is not None:
            return self._apply_request(text)
        return self._ask_month()

    def _handle_target(self, text: str) -> dict:
        if _normalize(text) in _DENY_WORDS:
            self._reset_state()
            return self._ask_intent("好的，已取消，不会拨打电话。您还可以告诉我其他要办的事：")
        if self._parse_action(text) is not None:
            return self._apply_request(text)
        choice = self._resolve_option(text)
        target = self._clean_target(choice if choice is not None else text)
        if not target:
            return self._ask_target()
        assert self.action is not None
        self.action["target"] = target
        self.pending_slot = None
        self.pending_options = []
        return self._ask_confirmation()

    def _handle_confirmation(self, text: str) -> dict:
        choice = self._resolve_option(text)
        normalized = _normalize(text)
        confirmed = choice == "确认" or (
            choice is None and normalized in _CONFIRM_WORDS
        )
        denied = choice == "取消" or (
            choice is None and normalized in _DENY_WORDS
        )
        if confirmed and not denied:
            self.awaiting_confirmation = False
            self.pending_slot = None
            self.pending_options = []
            return self._finish_action()
        if denied:
            self._reset_state()
            return self._ask_intent("好的，已取消，不会拨打电话。您还可以告诉我其他要办的事：")
        return self._ask_confirmation("请回复「确认」或「取消」。")

    # Replies / responses --------------------------------------------------

    def _ask_intent(self, prefix: str) -> dict:
        self.pending_slot = "intent"
        self.pending_options = self._make_options(_DEFAULT_OPTIONS)
        sentence = self._option_sentence(self.pending_options)
        return self._response(
            reply=f"{prefix}{sentence}。",
            options=self.pending_options,
            missing_slots=["intent"],
        )

    def _ask_month(self) -> dict:
        self.pending_slot = "month"
        self.pending_options = self._make_options(_MONTH_OPTIONS)
        labels = []
        for key in self.query_keys:
            if key in _MONTH_SLOT_KEYS:
                label = _SPEC_BY_KEY[key]["label"].removeprefix("查")
                if label not in labels:
                    labels.append(label)
        what = "和".join(labels) or "数据"
        sentence = self._option_sentence(self.pending_options)
        return self._response(
            reply=f"您想查哪个月的{what}？{sentence}。",
            options=self.pending_options,
            missing_slots=["month"],
            expected_fields=self._expected_fields(),
        )

    def _ask_target(self) -> dict:
        self.pending_slot = "target"
        self.pending_options = self._make_options(
            tuple((item, item) for item in _TARGET_OPTIONS)
        )
        verb = self.action["verb"] if self.action else "办理"
        sentence = self._option_sentence(self.pending_options)
        return self._response(
            reply=f"您要{verb}什么业务？可以直接说业务名称，例如{sentence}。",
            options=self.pending_options,
            missing_slots=["target"],
            risk="high",
            requires_confirmation=True,
            expected_fields=["人工确认"],
        )

    def _ask_confirmation(self, prefix: str | None = None) -> dict:
        assert self.action is not None
        self.awaiting_confirmation = True
        self.pending_slot = "confirmation"
        self.pending_options = self._make_options(_CONFIRM_OPTIONS)
        verb = self.action["verb"]
        target = self.action.get("target", "")
        if prefix is None:
            prefix = (
                f"您要{verb}「{target}」。这属于高风险操作，"
                "确认后我会转接人工客服，由您本人完成最后办理。"
            )
        sentence = self._option_sentence(self.pending_options)
        return self._response(
            reply=f"{prefix}{sentence}。",
            options=self.pending_options,
            missing_slots=["confirmation"],
            risk="high",
            requires_confirmation=True,
            expected_fields=["人工确认"],
        )

    def _finish_queries(self) -> dict:
        goals = self._build_goals()
        summary = " → ".join(goals)
        if goals == ["转人工"]:
            reply = "好的，将为您转接人工客服。可以开始通话。"
        else:
            reply = f"好的，{summary}。可以开始通话。"
        return self._response(
            reply=reply,
            goals=goals,
            ready=True,
            expected_fields=self._expected_fields(),
            summary=summary,
        )

    def _finish_action(self) -> dict:
        assert self.action is not None
        verb = self.action["verb"]
        target = self.action.get("target", "")
        goals = ["转人工"]
        summary = f"{verb}「{target}」→ 转人工"
        reply = (
            f"好的，已确认。将转接人工客服，由您本人完成{verb}「{target}」。"
            "可以开始通话。"
        )
        return self._response(
            reply=reply,
            goals=goals,
            ready=True,
            risk="high",
            requires_confirmation=True,
            expected_fields=["人工确认"],
            summary=summary,
        )

    # State helpers --------------------------------------------------------

    def _reset_state(self) -> None:
        self.query_keys = []
        self.wants_handoff = False
        self.action = None
        self.awaiting_confirmation = False
        self.slots = {}
        self.pending_slot = None
        self.pending_options = []

    def _build_goals(self) -> list[str]:
        goals: list[str] = []
        for key in self.query_keys:
            if key == "balance":
                goals.append("查话费")
            elif key == "plan":
                goals.append("查套餐")
            elif key == "data":
                month = self.slots.get("month", "当月")
                goals.append("查流量" if month == "当月" else f"查{month}流量")
            elif key == "bill":
                month = self.slots.get("month", "当月")
                goals.append("查账单" if month == "当月" else f"查{month}账单")
        if self.wants_handoff:
            goals.append("转人工")
        return goals

    def _intent_labels(self) -> list[str]:
        if self.action is not None:
            verb = self.action["verb"]
            target = self.action.get("target", "")
            return [f"{verb}{target}" if target else verb]
        labels = [_SPEC_BY_KEY[key]["label"] for key in self.query_keys]
        if self.wants_handoff:
            labels.append("转人工")
        return labels

    def _expected_fields(self) -> list[str]:
        if self.action is not None:
            return ["人工确认"]
        fields: list[str] = []
        for key in self.query_keys:
            field = _SPEC_BY_KEY[key]["expected"]
            if field not in fields:
                fields.append(field)
        if self.wants_handoff and "人工客服" not in fields:
            fields.append("人工客服")
        return fields

    def _filled_slots(self) -> dict[str, str]:
        if self.action is not None:
            filled = {"action": self.action["verb"]}
            if self.action.get("target"):
                filled["target"] = self.action["target"]
            return filled
        return dict(self.slots)

    @staticmethod
    def _make_options(pairs: tuple[tuple[str, str], ...]) -> list[dict]:
        return [
            {"value": value, "label": f"{index} {label}"}
            for index, (value, label) in enumerate(pairs, start=1)
        ]

    @staticmethod
    def _option_sentence(options: list[dict]) -> str:
        return "，".join(option["label"] for option in options)

    def _resolve_option(self, text: str) -> str | None:
        normalized = _normalize(text)
        if not normalized:
            return None
        digit = _CN_DIGITS.get(normalized, normalized)
        if digit.isdigit():
            index = int(digit) - 1
            if 0 <= index < len(self.pending_options):
                return self.pending_options[index]["value"]
        for option in self.pending_options:
            value = re.sub(r"\s+", "", option["value"])
            label = re.sub(r"\s+", "", option["label"])
            if normalized in (value, label):
                return option["value"]
        return None

    def _resolve_month(self, text: str) -> str | None:
        choice = self._resolve_option(text)
        if choice in ("当月", "上月"):
            return choice
        return self._parse_month(text)

    def _response(
        self,
        *,
        reply: str,
        options: list[dict] | None = None,
        intents: list[str] | None = None,
        goals: list[str] | None = None,
        missing_slots: list[str] | None = None,
        ready: bool = False,
        risk: str = "low",
        requires_confirmation: bool = False,
        expected_fields: list[str] | None = None,
        summary: str = "",
    ) -> dict:
        return {
            "reply": reply,
            "options": options or [],
            "intents": intents if intents is not None else self._intent_labels(),
            "goals": goals or [],
            "filled_slots": self._filled_slots(),
            "missing_slots": missing_slots or [],
            "ready": ready,
            "risk": risk,
            "requires_confirmation": requires_confirmation,
            "expected_fields": expected_fields or [],
            "summary": summary,
        }
