"""OpenAI 兼容 Chat Completions（同步 httpx）。"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.integrations.llm.base import ChatMessage, LlmError


def _normalize_base_url(base_url: str) -> str:
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        return root
    return f"{root}/v1"


def chat(
    *,
    messages: list[ChatMessage],
    model: str,
    base_url: str,
    api_key: str,
    timeout_sec: float = 120.0,
    temperature: float = 0.4,
) -> str:
    """非流式对话，返回 assistant 文本。"""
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
        return str(data["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise LlmError("模型响应格式异常，无法解析正文") from exc
