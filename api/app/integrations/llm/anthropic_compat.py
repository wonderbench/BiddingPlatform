"""Anthropic 原生 Messages API（同步 httpx，进程内连接复用）。

对外签名与 openai_compat.chat / chat_stream 对齐，业务域经 gateway 分派，不感知协议差异。
response_format / thinking 仅为签名兼容：Anthropic 无 json_object 模式，默认亦不开启 thinking，
JSON 约束完全依赖提示词，故这两个参数在此被忽略（不会触发 400 降级路径）。
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError, LlmResult, LlmUsage
from app.integrations.llm.http_pool import get_http_client
from app.integrations.net import describe_connect_error

ANTHROPIC_VERSION = "2023-06-01"
# Messages API 的 max_tokens 为必填；调用方未指定时给保守默认
DEFAULT_MAX_TOKENS = 4096

# Anthropic stop_reason → 业务层沿用的 OpenAI 语义（下游以 "length" 判截断）
_STOP_REASON_MAP = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
}


def _normalize_base_url(base_url: str) -> str:
    root = base_url.rstrip("/")
    return root if root.endswith("/v1") else f"{root}/v1"


def _build_request(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    temperature: float,
    max_tokens: int | None,
    stream: bool,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    system_parts = [m.content for m in messages if m.role == "system" and m.content]
    turns = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
    if not turns:
        raise LlmError("模型请求缺少用户消息")
    body: dict[str, Any] = {
        "model": model,
        "messages": turns,
        "max_tokens": int(max_tokens) if max_tokens and max_tokens > 0 else DEFAULT_MAX_TOKENS,
        # Anthropic temperature 上限为 1
        "temperature": min(max(temperature, 0.0), 1.0),
        "stream": stream,
    }
    if system_parts:
        body["system"] = "\n\n".join(system_parts)
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type": "application/json",
    }
    return f"{_normalize_base_url(base_url)}/messages", headers, body


def _usage(raw: object, prev: LlmUsage | None = None) -> LlmUsage:
    """input 侧含缓存读写，保持「prompt_tokens=本次全部输入」的口径与 OpenAI 一致。

    流式时 message_start 给 input、message_delta 给 output；缺失字段沿用 prev。
    """
    if not isinstance(raw, dict):
        return prev or LlmUsage(0, 0, 0)
    prompt = prev.prompt_tokens if prev else 0
    completion = prev.completion_tokens if prev else 0
    if "input_tokens" in raw or "cache_read_input_tokens" in raw:
        prompt = (
            int(raw.get("input_tokens") or 0)
            + int(raw.get("cache_creation_input_tokens") or 0)
            + int(raw.get("cache_read_input_tokens") or 0)
        )
    if "output_tokens" in raw:
        completion = int(raw.get("output_tokens") or 0)
    return LlmUsage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion)


def _error_from(status: int, body_text: str) -> LlmError:
    snippet = (body_text or "")[:200].replace("\n", " ")
    code = None
    try:
        data = json.loads(body_text or "")
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict) and isinstance(err.get("type"), str):
            code = err["type"]
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return LlmError(f"模型返回 HTTP {status}：{snippet}", status=status, code=code)


def _retry_delay(attempt: int, response: httpx.Response) -> float:
    delay: float = min(2**attempt, 8)
    ra = response.headers.get("Retry-After")
    if ra:
        try:
            delay = min(float(ra), 30.0)
        except ValueError:
            pass
    return delay


def _auth_error(status: int) -> LlmError:
    return LlmError("模型鉴权失败，请到「AI 设置」检查 API Key", status=status)


def chat(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    timeout_sec: float = 120.0,
    temperature: float = 0.4,
    max_tokens: int | None = None,
    response_format: dict | None = None,  # noqa: ARG001 — 签名兼容，见模块说明
    thinking: dict[str, Any] | None = None,  # noqa: ARG001
) -> LlmResult:
    """非流式对话；429/5xx（含 529 overloaded）有限退避，共 3 次尝试。"""
    url, headers, body = _build_request(
        messages=messages,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=False,
    )
    client = get_http_client()
    t0 = time.monotonic()
    retries = 0
    response: httpx.Response | None = None
    try:
        for attempt in range(3):
            response = client.post(url, headers=headers, json=body, timeout=timeout_sec)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt >= 2:
                    break
                retries += 1
                time.sleep(_retry_delay(attempt, response))
                continue
            break
    except httpx.HTTPError as exc:
        raise LlmError(f"模型网络错误：{describe_connect_error(exc)}") from exc

    assert response is not None
    duration_ms = (time.monotonic() - t0) * 1000
    if response.status_code in (401, 403):
        raise _auth_error(response.status_code)
    if response.status_code >= 400:
        raise _error_from(response.status_code, response.text)

    try:
        data = response.json()
        blocks = data["content"]
        # 只取 text 块；thinking / tool_use 等块不充当正文
        content = "".join(
            str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
        ).strip()
        stop = data.get("stop_reason")
        return LlmResult(
            content=content,
            usage=_usage(data.get("usage")),
            ttft_ms=round(duration_ms, 1),
            duration_ms=round(duration_ms, 1),
            finish_reason=_STOP_REASON_MAP.get(stop, stop) if stop else None,
            retries=retries,
        )
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise LlmError("模型响应格式异常，无法解析正文") from exc


def chat_stream(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    timeout_sec: float = 120.0,
    temperature: float = 0.4,
    max_tokens: int | None = None,
    response_format: dict | None = None,  # noqa: ARG001
    thinking: dict[str, Any] | None = None,  # noqa: ARG001
    on_delta: Callable[[str], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
) -> LlmResult:
    """流式对话：累积 text_delta 并回调 on_delta(accumulated)。

    首个正文 delta 前对 429/5xx/连接错误有限退避；之后不再重试。
    should_abort 为真或 on_delta 抛 LlmCancelled 时关闭上游流并抛 LlmCancelled。
    """
    url, headers, body = _build_request(
        messages=messages,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
    )
    accumulated = ""
    usage = LlmUsage(0, 0, 0)
    finish_reason: str | None = None
    ttft_ms: float | None = None
    t0 = time.monotonic()
    retries = 0
    saw_stop = False
    client = get_http_client()

    try:
        for attempt in range(3):
            try:
                with client.stream("POST", url, headers=headers, json=body, timeout=timeout_sec) as response:
                    if response.status_code in (401, 403):
                        raise _auth_error(response.status_code)
                    if response.status_code == 429 or response.status_code >= 500:
                        err_text = response.read().decode("utf-8", errors="replace")
                        if attempt >= 2:
                            raise _error_from(response.status_code, err_text)
                        retries += 1
                        time.sleep(_retry_delay(attempt, response))
                        continue
                    if response.status_code >= 400:
                        raise _error_from(
                            response.status_code, response.read().decode("utf-8", errors="replace")
                        )

                    for line in response.iter_lines():
                        if should_abort is not None and should_abort():
                            response.close()
                            raise LlmCancelled()
                        # SSE 的 event: 行冗余，事件类型以 data 内 type 为准
                        if not line.startswith("data:"):
                            continue
                        try:
                            data = json.loads(line[5:].strip())
                        except json.JSONDecodeError as exc:
                            raise LlmError("模型响应格式异常，无法解析正文") from exc
                        if not isinstance(data, dict):
                            raise LlmError("模型响应格式异常，无法解析正文")
                        etype = data.get("type")
                        if etype == "message_start":
                            msg = data.get("message")
                            usage = _usage(msg.get("usage") if isinstance(msg, dict) else None, usage)
                        elif etype == "content_block_delta":
                            delta = data.get("delta")
                            is_text = isinstance(delta, dict) and delta.get("type") == "text_delta"
                            piece = delta.get("text") if is_text else None
                            if not piece:
                                continue
                            if ttft_ms is None:
                                ttft_ms = (time.monotonic() - t0) * 1000
                            accumulated += str(piece)
                            if on_delta is not None:
                                try:
                                    on_delta(accumulated)
                                except LlmCancelled:
                                    response.close()
                                    raise
                        elif etype == "message_delta":
                            delta = data.get("delta")
                            stop = delta.get("stop_reason") if isinstance(delta, dict) else None
                            if stop:
                                finish_reason = _STOP_REASON_MAP.get(stop, str(stop))
                            usage = _usage(data.get("usage"), usage)
                        elif etype == "message_stop":
                            saw_stop = True
                            break
                        elif etype == "error":
                            err = data.get("error")
                            err = err if isinstance(err, dict) else {}
                            raise LlmError(
                                f"模型流式错误：{str(err.get('message') or '')[:200]}",
                                code=err.get("type") if isinstance(err.get("type"), str) else None,
                            )
                break
            except (LlmCancelled, LlmError):
                raise
            except httpx.HTTPError as exc:
                if accumulated or attempt >= 2:
                    raise LlmError(f"模型网络错误：{describe_connect_error(exc)}") from exc
                retries += 1
                time.sleep(min(2**attempt, 8))
                continue
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise LlmError("模型响应格式异常，无法解析正文") from exc

    # 无 message_stop 且无 stop_reason：标记不完整，不伪造正文
    if not saw_stop and finish_reason is None:
        finish_reason = "incomplete_stream"

    duration_ms = (time.monotonic() - t0) * 1000
    return LlmResult(
        content=accumulated,
        usage=usage,
        ttft_ms=round(ttft_ms, 1) if ttft_ms is not None else None,
        duration_ms=round(duration_ms, 1),
        finish_reason=finish_reason,
        retries=retries,
    )
