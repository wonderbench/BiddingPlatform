"""LLM 能力探测与结构化调用（按 model_id，无独立 capability 表）。

DeepSeek V4 默认 thinking；结构化任务必须显式关闭。
泛化 HTTP 400 不得 fail-open 同时剥掉 thinking 与 JSON Output。
"""

from __future__ import annotations

from typing import Any

from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError, LlmResult
from app.integrations.llm.openai_compat import THINKING_DISABLED


def supports_thinking_control(model_id: str | None) -> bool:
    """是否应发送 thinking 控制字段（关闭默认推理）。"""
    mid = (model_id or "").strip().lower()
    # DeepSeek V3.2+/V4 文档支持 thinking；未知模型不发送以免 400
    return "deepseek" in mid and ("v4" in mid or "reasoner" in mid or "v3.2" in mid)


def supports_json_object(model_id: str | None) -> bool:
    """是否默认请求 response_format=json_object。"""
    mid = (model_id or "").strip().lower()
    if not mid:
        return True
    # 绝大多数 OpenAI 兼容网关支持；明确不支持的可在此排除
    return True


def _error_mentions_unsupported_field(message: str, field: str) -> bool:
    msg = (message or "").lower()
    if field not in msg:
        return False
    # 需同时像参数/字段不支持，避免误伤业务 400
    return any(
        tip in msg
        for tip in (
            "unknown",
            "unsupported",
            "invalid",
            "not support",
            "not supported",
            "unexpected",
            "extra",
        )
    ) or "400" in msg


def chat_structured(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    temperature: float = 0.4,
    max_tokens: int | None = None,
    timeout_sec: float = 120.0,
    want_json: bool = True,
    disable_thinking: bool = True,
) -> LlmResult:
    """结构化任务统一入口：按能力装配参数；仅对明确不支持字段降级一次。"""
    kwargs: dict[str, Any] = {
        "messages": messages,
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout_sec": timeout_sec,
    }
    if want_json and supports_json_object(model):
        kwargs["response_format"] = {"type": "json_object"}
    if disable_thinking and supports_thinking_control(model):
        kwargs["thinking"] = THINKING_DISABLED

    try:
        return openai_compat.chat(**kwargs)
    except LlmError as exc:
        msg = exc.message or ""
        stripped = dict(kwargs)
        changed = False
        # 仅当错误明确指向该字段时剥掉；禁止「任意 400 → 双剥」
        if "thinking" in stripped and _error_mentions_unsupported_field(msg, "thinking"):
            stripped.pop("thinking", None)
            changed = True
        if "response_format" in stripped and _error_mentions_unsupported_field(
            msg, "response_format"
        ):
            stripped.pop("response_format", None)
            changed = True
        if not changed:
            raise
        return openai_compat.chat(**stripped)
