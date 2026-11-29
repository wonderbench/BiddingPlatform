"""LLM 能力探测与结构化调用（按 model_id，无独立 capability 表）。

DeepSeek V4 默认 thinking；结构化任务必须显式关闭。
泛化 HTTP 400 不得 fail-open 同时剥掉 thinking 与 JSON Output。
降级仅依据 LlmError.param / 明确 unsupported 语义，不靠「字段名+任意400」。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.integrations.llm import gateway, openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError, LlmResult
from app.integrations.llm.openai_compat import THINKING_DISABLED


def supports_thinking_control(model_id: str | None) -> bool:
    """是否应发送 thinking 控制字段（关闭默认推理）。"""
    mid = (model_id or "").strip().lower()
    return "deepseek" in mid and ("v4" in mid or "reasoner" in mid or "v3.2" in mid)


def supports_json_object(model_id: str | None) -> bool:
    """是否默认请求 response_format=json_object。"""
    mid = (model_id or "").strip().lower()
    if not mid:
        return True
    return True


def _field_unsupported(exc: LlmError, field: str) -> bool:
    """仅当错误明确指向该请求字段不支持时才降级。

    仅有 param=field 不够：须同时有 unsupported/unknown 语义或 unsupported_parameter 类 code。
    """
    msg = (exc.message or "").lower()
    code = (getattr(exc, "code", None) or "").lower()
    param_hit = getattr(exc, "param", None) == field
    unsupported_tips = (
        "unknown",
        "unsupported",
        "not support",
        "not supported",
        "unexpected",
    )
    tip_hit = any(tip in msg for tip in unsupported_tips)
    code_hit = code in ("unsupported_parameter", "invalid_request_error")
    if param_hit and (tip_hit or code == "unsupported_parameter"):
        return True
    if code_hit and field in msg and tip_hit:
        return True
    if field not in msg:
        return False
    return any(
        tip in msg
        for tip in (
            "unknown parameter",
            "unsupported parameter",
            "not support",
            "not supported",
            f"unexpected `{field}`",
            f"unexpected '{field}'",
        )
    )


def _build_kwargs(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    protocol: str = "openai",
    temperature: float,
    max_tokens: int | None,
    timeout_sec: float,
    want_json: bool,
    disable_thinking: bool,
    on_delta: Callable[[str], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
    stream: bool = False,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "messages": messages,
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
        "protocol": protocol,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout_sec": timeout_sec,
    }
    if want_json and supports_json_object(model):
        kwargs["response_format"] = {"type": "json_object"}
    if disable_thinking and supports_thinking_control(model):
        kwargs["thinking"] = THINKING_DISABLED
    if stream:
        if on_delta is not None:
            kwargs["on_delta"] = on_delta
        if should_abort is not None:
            kwargs["should_abort"] = should_abort
    return kwargs


def _retry_without_unsupported(
    *,
    call: Callable[..., LlmResult],
    kwargs: dict[str, Any],
    exc: LlmError,
) -> LlmResult:
    if isinstance(exc, LlmCancelled):
        raise exc
    stripped = dict(kwargs)
    changed = False
    if "thinking" in stripped and _field_unsupported(exc, "thinking"):
        stripped.pop("thinking", None)
        changed = True
    if "response_format" in stripped and _field_unsupported(exc, "response_format"):
        stripped.pop("response_format", None)
        changed = True
    if not changed:
        raise exc
    return call(**stripped)


def chat_structured(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    protocol: str = "openai",
    temperature: float = 0.4,
    max_tokens: int | None = None,
    timeout_sec: float = 120.0,
    want_json: bool = True,
    disable_thinking: bool = True,
) -> LlmResult:
    """结构化非流式入口。"""
    kwargs = _build_kwargs(
        messages=messages,
        model=model,
        base_url=base_url,
        api_key=api_key,
        protocol=protocol,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout_sec=timeout_sec,
        want_json=want_json,
        disable_thinking=disable_thinking,
        stream=False,
    )
    try:
        return gateway.chat(**kwargs)
    except LlmError as exc:
        return _retry_without_unsupported(call=gateway.chat, kwargs=kwargs, exc=exc)


def chat_structured_stream(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    protocol: str = "openai",
    temperature: float = 0.4,
    max_tokens: int | None = None,
    timeout_sec: float = 120.0,
    want_json: bool = True,
    disable_thinking: bool = True,
    on_delta: Callable[[str], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
) -> LlmResult:
    """结构化流式入口（目录 JSON 等）；能力与降级规则同 chat_structured。"""
    kwargs = _build_kwargs(
        messages=messages,
        model=model,
        base_url=base_url,
        api_key=api_key,
        protocol=protocol,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout_sec=timeout_sec,
        want_json=want_json,
        disable_thinking=disable_thinking,
        on_delta=on_delta,
        should_abort=should_abort,
        stream=True,
    )
    try:
        return gateway.chat_stream(**kwargs)
    except LlmCancelled:
        raise
    except LlmError as exc:
        return _retry_without_unsupported(
            call=gateway.chat_stream, kwargs=kwargs, exc=exc
        )
