"""进程级 httpx 客户端复用 + 可选 429 有限重试。"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_client: httpx.Client | None = None


def get_http_client() -> httpx.Client:
    """Worker/API 进程内复用 TLS 连接。"""
    global _client
    with _lock:
        closed = bool(getattr(_client, "is_closed", False)) if _client is not None else True
        if _client is None or closed:
            _client = httpx.Client(
                timeout=httpx.Timeout(120.0, connect=30.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                # 不隐式继承 shell 的 HTTP(S)_PROXY，避免代理退出后全部请求瞬间失败
                trust_env=False,
            )
        return _client


def close_http_client() -> None:
    global _client
    with _lock:
        if _client is not None and not _client.is_closed:
            _client.close()
        _client = None


def request_with_retry(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json: dict[str, Any] | None = None,
    timeout_sec: float = 120.0,
    max_retries: int = 2,
) -> httpx.Response:
    """对 429 / 5xx 有限退避重试；尊重 Retry-After。"""
    client = get_http_client()
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            response = client.request(
                method,
                url,
                headers=headers,
                json=json,
                timeout=timeout_sec,
            )
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise
            time.sleep(min(2**attempt, 8))
            continue

        if response.status_code == 429 or response.status_code >= 500:
            if attempt >= max_retries:
                return response
            retry_after = response.headers.get("Retry-After")
            delay = 1.0
            if retry_after:
                try:
                    delay = min(float(retry_after), 30.0)
                except ValueError:
                    delay = min(2**attempt, 8)
            else:
                delay = min(2**attempt, 8)
            logger.warning(
                "LLM HTTP %s retry attempt=%s delay=%.1fs",
                response.status_code,
                attempt + 1,
                delay,
            )
            time.sleep(delay)
            continue
        return response

    if last_exc:
        raise last_exc
    raise RuntimeError("request_with_retry exhausted")
