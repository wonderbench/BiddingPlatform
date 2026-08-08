"""OpenAI 兼容 Chat Completions（同步 httpx，进程内连接复用）。"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.integrations.llm.base import ChatMessage, LlmError, LlmResult, LlmUsage
from app.integrations.llm.http_pool import get_http_client


def _normalize_base_url(base_url: str) -> str:
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        return root
    return f"{root}/v1"


def _usage_from_raw(usage_raw: object) -> LlmUsage:
    if not isinstance(usage_raw, dict):
        return LlmUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    return LlmUsage(
        prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
        completion_tokens=int(usage_raw.get("completion_tokens") or 0),
        total_tokens=int(usage_raw.get("total_tokens") or 0),
    )


def chat(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    timeout_sec: float = 120.0,
    temperature: float = 0.4,
    max_tokens: int | None = None,
    response_format: dict | None = None,
) -> LlmResult:
    """非流式对话，返回 assistant 文本与 token 用量（缺失时记 0）。

    response_format：可选透传（如 json_schema）。部分兼容网关不支持时会 400；
    调用方若需回退，可捕获后去掉 response_format 重试（本层不自动吞语义）。
    """
    url = f"{_normalize_base_url(base_url)}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens is not None and max_tokens > 0:
        body["max_tokens"] = int(max_tokens)
    if response_format is not None:
        body["response_format"] = response_format

    client = get_http_client()
    t0 = time.monotonic()
    retries = 0
    response: httpx.Response | None = None
    try:
        for attempt in range(3):
            response = client.post(url, headers=headers, json=body, timeout=timeout_sec)
            if response.status_code in (429,) or response.status_code >= 500:
                if attempt >= 2:
                    break
                retries += 1
                delay = min(2**attempt, 8)
                ra = response.headers.get("Retry-After")
                if ra:
                    try:
                        delay = min(float(ra), 30.0)
                    except ValueError:
                        pass
                time.sleep(delay)
                continue
            break
    except httpx.HTTPError as exc:
        raise LlmError(f"模型网络错误：{type(exc).__name__}") from exc

    assert response is not None
    duration_ms = (time.monotonic() - t0) * 1000

    if response.status_code == 401 or response.status_code == 403:
        raise LlmError("模型鉴权失败，请到「AI 设置」检查 API Key")
    if response.status_code >= 400:
        snippet = response.text[:200].replace("\n", " ")
        raise LlmError(f"模型返回 HTTP {response.status_code}：{snippet}")

    try:
        data = response.json()
        content = str(data["choices"][0]["message"]["content"]).strip()
        usage = _usage_from_raw(data.get("usage"))
        finish = None
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            finish = choices[0].get("finish_reason")
        return LlmResult(
            content=content,
            usage=usage,
            ttft_ms=round(duration_ms, 1),
            duration_ms=round(duration_ms, 1),
            finish_reason=str(finish) if finish else None,
            retries=retries,
        )
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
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
    response_format: dict | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> LlmResult:
    """流式对话：累积正文并回调 on_delta(accumulated)，返回最终 LlmResult。

    response_format 透传规则同 chat()：不支持时由调用方决定是否去字段重试。
    """
    url = f"{_normalize_base_url(base_url)}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if max_tokens is not None and max_tokens > 0:
        body["max_tokens"] = int(max_tokens)
    if response_format is not None:
        body["response_format"] = response_format

    accumulated = ""
    usage = LlmUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    finish_reason: str | None = None
    ttft_ms: float | None = None
    t0 = time.monotonic()

    try:
        client = get_http_client()
        with client.stream("POST", url, headers=headers, json=body, timeout=timeout_sec) as response:
            if response.status_code == 401 or response.status_code == 403:
                raise LlmError("模型鉴权失败，请到「AI 设置」检查 API Key")
            if response.status_code >= 400:
                snippet = response.read().decode("utf-8", errors="replace")[:200].replace(
                    "\n", " "
                )
                raise LlmError(f"模型返回 HTTP {response.status_code}：{snippet}")

            for line in response.iter_lines():
                if not line:
                    continue
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError as exc:
                    raise LlmError("模型响应格式异常，无法解析正文") from exc
                if not isinstance(data, dict):
                    raise LlmError("模型响应格式异常，无法解析正文")

                usage_raw = data.get("usage")
                if isinstance(usage_raw, dict):
                    usage = _usage_from_raw(usage_raw)

                choices = data.get("choices")
                if not isinstance(choices, list) or not choices:
                    continue
                choice0 = choices[0] if isinstance(choices[0], dict) else {}
                if isinstance(choice0, dict) and choice0.get("finish_reason"):
                    finish_reason = str(choice0.get("finish_reason"))
                delta = choice0.get("delta") if isinstance(choice0, dict) else None
                if not isinstance(delta, dict):
                    continue
                piece = delta.get("content")
                if piece is None or piece == "":
                    continue
                if ttft_ms is None:
                    ttft_ms = (time.monotonic() - t0) * 1000
                accumulated += str(piece)
                if on_delta is not None:
                    on_delta(accumulated)
    except LlmError:
        raise
    except httpx.HTTPError as exc:
        raise LlmError(f"模型网络错误：{type(exc).__name__}") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise LlmError("模型响应格式异常，无法解析正文") from exc

    duration_ms = (time.monotonic() - t0) * 1000
    return LlmResult(
        content=accumulated,
        usage=usage,
        ttft_ms=round(ttft_ms, 1) if ttft_ms is not None else None,
        duration_ms=round(duration_ms, 1),
        finish_reason=finish_reason,
        retries=0,
    )
