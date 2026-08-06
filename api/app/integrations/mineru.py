"""MinerU Token 轻量校验。"""

import time

import httpx

MINERU_API_ROOT = "https://mineru.net/api/v4"


async def test_mineru_token(token: str, timeout_sec: float = 10.0) -> tuple[bool, str, int | None]:
    if not token.strip():
        return False, "Token 不能为空", None

    start = time.perf_counter()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=timeout_sec) as client:
            # 轻量探测：无业务 payload 时通常 4xx，可区分网络与鉴权
            response = await client.post(
                f"{MINERU_API_ROOT}/file-urls/batch",
                headers=headers,
                json={},
            )
    except httpx.HTTPError as exc:
        return False, f"网络错误: {type(exc).__name__}", None

    latency_ms = int((time.perf_counter() - start) * 1000)
    if response.status_code in (200, 400, 401, 403, 422):
        if response.status_code == 401 or response.status_code == 403:
            return False, "Token 鉴权失败", latency_ms
        return True, "Token 可用（已连通 MinerU API）", latency_ms
    return False, f"MinerU 返回 HTTP {response.status_code}", latency_ms
