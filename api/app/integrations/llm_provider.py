"""LLM 提供商连通性探测（服务端 httpx，不落日志密钥）。"""

import time

import httpx

from app.domains.settings_ai.enums import ProviderProtocol
from app.integrations.net import describe_connect_error


def _normalize_base_url(base_url: str) -> str:
    return base_url.rstrip("/")


async def test_llm_connection(
    protocol: str,
    base_url: str,
    api_key: str,
    timeout_sec: float = 15.0,
) -> tuple[bool, str, int | None]:
    root = _normalize_base_url(base_url)
    headers: dict[str, str] = {}
    url: str

    if protocol == ProviderProtocol.OPENAI:
        headers["Authorization"] = f"Bearer {api_key}"
        url = f"{root}/models"
    elif protocol == ProviderProtocol.ANTHROPIC:
        headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
        url = f"{root}/models" if root.endswith("/v1") else f"{root}/v1/models"
    else:
        return False, f"未知协议: {protocol}", None

    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout_sec, trust_env=False) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return False, f"网络错误: {describe_connect_error(exc)}", None

    latency_ms = int((time.perf_counter() - start) * 1000)
    if response.status_code in (200, 401, 403):
        if response.status_code == 200:
            return True, "连接成功", latency_ms
        return False, "鉴权失败，请检查 API Key", latency_ms
    return False, f"远端返回 HTTP {response.status_code}", latency_ms
