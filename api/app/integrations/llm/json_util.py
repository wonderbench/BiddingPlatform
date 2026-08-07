"""LLM 文本输出 → JSON 解析公共助手。

各域（parse / outline / plan）从 LLM 输出中抽取 JSON 统一走这里，
禁止在域内复制实现（历史上有 4 处 `_extract_json_object` + 1 处
`_extract_json_array` 重复，已收敛）。失败统一抛 LlmError，
错误文案带调用方 kind 语义，便于 Job 错误与前端提示定位。
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.integrations.llm.base import LlmError

# 匹配 ```json ... ``` 代码围栏（首尾可带语言标记）
_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```")


def _strip_fence(text: str) -> str:
    """剥掉常见代码围栏；兼容围栏捕获与逐行去除两种历史写法。"""
    cleaned = text.strip()
    fence = _FENCE_RE.search(cleaned)
    if fence:
        return fence.group(1).strip()
    if cleaned.startswith("```"):
        return re.sub(r"^```(?:json)?\s*", "", cleaned).strip()
    return cleaned


def extract_json_object(text: str, *, kind: str = "JSON") -> dict[str, Any]:
    """从 LLM 输出中截取首个 `{}` 并解析为 dict；失败抛 LlmError。"""
    cleaned = _strip_fence(text)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LlmError(f"模型未返回可解析的{kind}对象")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LlmError(f"{kind} JSON 解析失败") from exc
    if not isinstance(data, dict):
        raise LlmError(f"{kind} JSON 应为对象")
    return data


def extract_json_array(text: str, *, kind: str = "JSON", hint: str = "") -> list[dict[str, Any]]:
    """从 LLM 输出中截取首个 `[]` 并解析为 dict 列表；失败抛 LlmError。

    hint 追加在失败文案尾部（如「，请手动编辑保存」的操作指引）。
    """
    cleaned = _strip_fence(text)
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start < 0 or end <= start:
        raise LlmError(f"模型未返回可解析的{kind}数组")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LlmError(f"{kind} JSON 解析失败{hint}") from exc
    if not isinstance(data, list):
        raise LlmError(f"{kind} JSON 应为数组")
    return [x for x in data if isinstance(x, dict)]
