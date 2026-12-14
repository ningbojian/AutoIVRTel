"""Heuristics that turn raw ASR text from a real phone call into IVR structure.

The simulator trees carry menu options and answers as explicit metadata. A
real executor only sends recognized text, so the bridge needs a best-effort
parser for common Chinese IVR menus and result sentences.
"""
from __future__ import annotations

import re

from .types import CallGoal, GoalKind

_SENTENCE_SPLIT = re.compile(r"[。！？!?；;\n]+")
_CLAUSE_SPLIT = re.compile(r"[，,]+")
_LIST_SPLIT = re.compile(r"\s+(?=\d\s*[、.．:：])")
_ANSWER_SPLIT = re.compile(r"[。！？!?；;\n，,]+")
_ANSWER_VALUE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:元|块|GB|G|MB|M|分钟|条|次|分(?!钟))",
    re.IGNORECASE,
)
_VOICE_HINTS = ("请说", "您可以说", "请讲", "说出")
_WAIT_HINTS = (
    "请稍候",
    "请稍等",
    "不要挂机",
    "请勿挂机",
    "请勿挂断",
    "请不要挂断",
    "正在为您转接",
    "正在转接",
    "正在排队",
    "等待音乐",
)
_LABEL_PREFIXES = ("如需", "如果需要", "需要", "请", "直接", "可", "想要", "要")


def parse_menu_options(text: str) -> list[dict]:
    """Extract ``{"digit", "label"}`` pairs from a spoken IVR menu.

    Supports the common shapes:

    - ``话费查询请按1，转人工请按0``
    - ``按1查询话费，按0转人工``
    - ``1、话费查询  2、流量查询``
    - ``press 1 for billing``
    """
    options: list[dict] = []
    seen: set[str] = set()
    for sentence in _SENTENCE_SPLIT.split(text or ""):
        for chunk in _LIST_SPLIT.split(sentence):
            for clause in _CLAUSE_SPLIT.split(chunk):
                option = _option_from_clause(clause)
                if option is None:
                    continue
                digit, label = option
                if digit in seen:
                    continue
                seen.add(digit)
                options.append({"digit": digit, "label": label})
    return options


def is_voice_prompt(text: str) -> bool:
    return any(hint in (text or "") for hint in _VOICE_HINTS)


def is_wait_prompt(text: str) -> bool:
    """True for hold/transfer/queue messages that need no decision."""
    return any(hint in (text or "") for hint in _WAIT_HINTS)


def extract_answer(text: str, goal: CallGoal) -> str:
    """Return the sentence that looks like the requested query result.

    Requires both a goal keyword and a number with a unit, so plain menu
    prompts such as ``话费查询请按1`` are not mistaken for answers.
    """
    if goal.kind is not GoalKind.QUERY:
        return ""
    keywords = tuple(word for word in goal.answer_keywords if word)
    if not keywords:
        return ""
    for sentence in _ANSWER_SPLIT.split(text or ""):
        candidate = sentence.strip(" ，,、")
        if not candidate or not any(word in candidate for word in keywords):
            continue
        if not _ANSWER_VALUE.search(candidate):
            continue
        return candidate[:200]
    return ""


def _option_from_clause(clause: str) -> tuple[str, str] | None:
    cleaned = clause.strip(" ，,、。；;:：")
    if not cleaned:
        return None

    # Label before the key: "话费查询请按1".
    match = re.search(
        r"(?P<label>[^0-9]{2,}?)(?:请)?按(?:键)?\s*(?P<digit>\d)\s*(?:号键)?",
        cleaned,
    )
    if match:
        label = _clean_label(match.group("label"))
        if _valid_label(label):
            return match.group("digit"), label

    # Key before the label: "按1查询话费".
    match = re.search(
        r"按(?:键)?\s*(?P<digit>\d)\s*(?:号键)?\s*(?P<label>.+)",
        cleaned,
    )
    if match:
        label = _clean_label(match.group("label"))
        if _valid_label(label):
            return match.group("digit"), label

    # "press 1 for billing".
    match = re.search(
        r"press\s+(?P<digit>\d)\s+(?:for\s+)?(?P<label>.+)",
        cleaned,
        re.IGNORECASE,
    )
    if match:
        label = _clean_label(match.group("label"))
        if _valid_label(label):
            return match.group("digit"), label

    # List style: "1、话费查询" / "1. 话费查询" / "1 话费查询".
    match = re.match(
        r"(?P<digit>\d)\s*(?:[、.．:：]|\s)\s*(?P<label>.+)",
        cleaned,
    )
    if match:
        label = _clean_label(match.group("label"))
        if _valid_label(label):
            return match.group("digit"), label

    return None


def _clean_label(text: str) -> str:
    label = text.strip(" ，,、。；;:：-—")
    for prefix in _LABEL_PREFIXES:
        if label.startswith(prefix) and len(label) > len(prefix) + 1:
            label = label[len(prefix) :]
            break
    for suffix in ("请", "按键"):
        if label.endswith(suffix) and len(label) > len(suffix) + 1:
            label = label[: -len(suffix)]
    return label.strip()


def _valid_label(label: str) -> bool:
    if len(label) < 2:
        return False
    if re.fullmatch(r"\d+(?:\.\d+)?\s*(?:元|块|GB|G|MB|M|分钟|条|次|分)", label):
        return False
    return any(not char.isdigit() for char in label)
