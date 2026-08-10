"""OpenAI 兼容 Chat Completions（同步 httpx，进程内连接复用）。"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError, LlmResult, LlmUsage
from app.integrations.llm.http_pool import get_http_client
from app.integrations.net import describe_connect_error

# DeepSeek V4 等：结构化任务默认关闭 thinking，避免推理耗尽 max_tokens
THINKING_DISABLED: dict[str, str] = {"type": "disabled"}


def _normalize_base_url(base_url: str) -> str:
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        return root
    return f"{root}/v1"


def _usage_from_raw(usage_raw: object) -> LlmUsage:
    if not isinstance(usage_raw, dict):
        return LlmUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    reasoning = 0
    details = usage_raw.get("completion_tokens_details")
    if isinstance(details, dict):
        reasoning = int(details.get("reasoning_tokens") or 0)
    # 部分网关平铺 reasoning_tokens
    if not reasoning:
        reasoning = int(usage_raw.get("reasoning_tokens") or 0)
    return LlmUsage(
        prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
        completion_tokens=int(usage_raw.get("completion_tokens") or 0),
        total_tokens=int(usage_raw.get("total_tokens") or 0),
        reasoning_tokens=reasoning,
    )


def _message_content(message: dict[str, Any]) -> str:
    """只取最终正文；reasoning_content 永不充当 content。"""
    raw = message.get("content")
    if raw is None:
        return ""
    return str(raw).strip()


def _llm_http_error(status: int, body_text: str) -> LlmError:
    """统一解析 HTTP 错误体中的 code/param，供 chat 与 chat_stream 共用。"""
    snippet = (body_text or "")[:200].replace("\n", " ")
    param = None
    code = None
    try:
        err_body = json.loads(body_text or "")
        err = err_body.get("error") if isinstance(err_body, dict) else None
        if isinstance(err, dict):
            param = err.get("param") if isinstance(err.get("param"), str) else None
            code = err.get("code") if isinstance(err.get("code"), str) else None
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return LlmError(
        f"模型返回 HTTP {status}：{snippet}",
        status=status,
        code=code,
        param=param,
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
    thinking: dict[str, Any] | None = None,
) -> LlmResult:
    """非流式对话，返回 assistant 文本与 token 用量（缺失时记 0）。

    response_format / thinking：可选透传。部分兼容网关不支持时会 400；
    调用方若需回退，可捕获后去掉字段重试（本层不自动吞语义）。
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
    if thinking is not None:
        body["thinking"] = thinking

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
        raise LlmError(f"模型网络错误：{describe_connect_error(exc)}") from exc

    assert response is not None
    duration_ms = (time.monotonic() - t0) * 1000

    if response.status_code == 401 or response.status_code == 403:
        raise LlmError(
            "模型鉴权失败，请到「AI 设置」检查 API Key",
            status=response.status_code,
        )
    if response.status_code >= 400:
        raise _llm_http_error(response.status_code, response.text)

    try:
        data = response.json()
        message = data["choices"][0]["message"]
        if not isinstance(message, dict):
            raise LlmError("模型响应格式异常，无法解析正文")
        content = _message_content(message)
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
    except LlmError:
        raise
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
    thinking: dict[str, Any] | None = None,
    on_delta: Callable[[str], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
) -> LlmResult:
    """流式对话：累积正文并回调 on_delta(accumulated)，返回最终 LlmResult。

    仅累积 delta.content；忽略 reasoning_content。
    should_abort 为真或 on_delta 抛 LlmCancelled 时关闭上游流并抛 LlmCancelled。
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
    if thinking is not None:
        body["thinking"] = thinking

    accumulated = ""
    usage = LlmUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    finish_reason: str | None = None
    ttft_ms: float | None = None
    t0 = time.monotonic()
    retries = 0
    saw_done = False
    got_content_delta = False

    client = get_http_client()
    try:
        for attempt in range(3):
            try:
                with client.stream(
                    "POST", url, headers=headers, json=body, timeout=timeout_sec
                ) as response:
                    if response.status_code == 401 or response.status_code == 403:
                        raise LlmError(
                            "模型鉴权失败，请到「AI 设置」检查 API Key",
                            status=response.status_code,
                        )
                    # 首包前对 429/5xx 有限退避；已收到正文 delta 后不再重试
                    if response.status_code in (429,) or response.status_code >= 500:
                        err_text = response.read().decode("utf-8", errors="replace")
                        if got_content_delta or attempt >= 2:
                            raise _llm_http_error(response.status_code, err_text)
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
                    if response.status_code >= 400:
                        err_text = response.read().decode("utf-8", errors="replace")
                        raise _llm_http_error(response.status_code, err_text)

                    for line in response.iter_lines():
                        if should_abort is not None and should_abort():
                            response.close()
                            raise LlmCancelled()
                        if not line:
                            continue
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            saw_done = True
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
                        # 只取最终正文增量，忽略 reasoning_content
                        piece = delta.get("content")
                        if piece is None or piece == "":
                            continue
                        got_content_delta = True
                        if ttft_ms is None:
                            ttft_ms = (time.monotonic() - t0) * 1000
                        accumulated += str(piece)
                        if on_delta is not None:
                            try:
                                on_delta(accumulated)
                            except LlmCancelled:
                                response.close()
                                raise
                break
            except LlmCancelled:
                raise
            except LlmError:
                raise
            except httpx.HTTPError as exc:
                # 连接类错误仅在首包前重试，与 429/5xx 同为 3 次退避
                if got_content_delta or attempt >= 2:
                    raise LlmError(f"模型网络错误：{describe_connect_error(exc)}") from exc
                retries += 1
                time.sleep(min(2**attempt, 8))
                continue
    except LlmCancelled:
        raise
    except LlmError:
        raise
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise LlmError("模型响应格式异常，无法解析正文") from exc

    # 流无 [DONE] 且无 finish_reason：标记不完整，不伪造正文
    if not saw_done and finish_reason is None:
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
