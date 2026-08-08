"""LLM 文本输出 → JSON 解析公共助手。

各域（parse / outline / plan）从 LLM 输出中抽取 JSON 统一走这里，
禁止在域内复制实现（历史上有 4 处 `_extract_json_object` + 1 处
`_extract_json_array` 重复，已收敛）。失败统一抛 LlmError，
错误文案带调用方 kind 语义，便于 Job 错误与前端提示定位。
"""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.integrations.llm.base import LlmError, LlmResult

# 匹配 ```json ... ``` 代码围栏（首尾可带语言标记）
_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```")

T = TypeVar("T", bound=BaseModel)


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


def extract_json_array(
    text: str,
    *,
    kind: str = "JSON",
    hint: str = "",
    strict: bool = False,
) -> list[dict[str, Any]]:
    """从 LLM 输出中截取首个 `[]` 并解析为 dict 列表；失败抛 LlmError。

    hint 追加在失败文案尾部（如「，请手动编辑保存」的操作指引）。
    strict=False（默认）：过滤非对象项，保持历史兼容。
    strict=True：任一非对象项直接失败，避免静默丢项掩盖错误。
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
    if strict:
        for i, item in enumerate(data):
            if not isinstance(item, dict):
                raise LlmError(f"{kind} JSON 第 {i + 1} 项应为对象")
        return data
    return [x for x in data if isinstance(x, dict)]


def extract_and_validate_object(text: str, *, model: type[T], kind: str) -> T:
    """先抽 JSON 对象，再按阶段 DTO 校验；ValidationError 转为 LlmError。"""
    raw = extract_json_object(text, kind=kind)
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        # 只取首条错误，避免把整段 pydantic 堆栈暴露给 Job 文案
        err0 = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in err0.get("loc", ())) or "?"
        msg = err0.get("msg") or "校验失败"
        raise LlmError(f"{kind}结构校验失败：{loc} {msg}") from exc


def reject_if_finish_length(llm_out: LlmResult, *, kind: str) -> None:
    """JSON 路径：finish_reason=length 视为不完整，禁止发布。"""
    reason = (llm_out.finish_reason or "").strip().lower()
    if reason == "length":
        raise LlmError(f"{kind}因输出长度截断不完整，不予采用")
