"""OpenAI 兼容 Chat Completions（同步 httpx）。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from app.integrations.llm.base import ChatMessage, LlmError, LlmResult, LlmUsage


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
) -> LlmResult:
    """非流式对话，返回 assistant 文本与 token 用量（缺失时记 0）。"""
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
    try:
        with httpx.Client(timeout=timeout_sec) as client:
            response = client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise LlmError(f"模型网络错误：{type(exc).__name__}") from exc

    if response.status_code == 401 or response.status_code == 403:
        raise LlmError("模型鉴权失败，请到「AI 设置」检查 API Key")
    if response.status_code >= 400:
        snippet = response.text[:200].replace("\n", " ")
        raise LlmError(f"模型返回 HTTP {response.status_code}：{snippet}")

    try:
        data = response.json()
        content = str(data["choices"][0]["message"]["content"]).strip()
        usage = _usage_from_raw(data.get("usage"))
        return LlmResult(content=content, usage=usage)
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
    on_delta: Callable[[str], None] | None = None,
) -> LlmResult:
    """流式对话：累积正文并回调 on_delta(accumulated)，返回最终 LlmResult。"""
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
        # 部分厂商会忽略；有则用于最终 usage
        "stream_options": {"include_usage": True},
    }
    if max_tokens is not None and max_tokens > 0:
        body["max_tokens"] = int(max_tokens)

    accumulated = ""
    usage = LlmUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)

    try:
        with httpx.Client(timeout=timeout_sec) as client:
            with client.stream("POST", url, headers=headers, json=body) as response:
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
                    delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
                    if not isinstance(delta, dict):
                        continue
                    piece = delta.get("content")
                    if piece is None or piece == "":
                        continue
                    accumulated += str(piece)
                    if on_delta is not None:
                        on_delta(accumulated)
    except LlmError:
        raise
    except httpx.HTTPError as exc:
        raise LlmError(f"模型网络错误：{type(exc).__name__}") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise LlmError("模型响应格式异常，无法解析正文") from exc

    return LlmResult(content=accumulated, usage=usage)
