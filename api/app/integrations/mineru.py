"""MinerU HTTP 适配器。

TODO: 官方 batch 上传 + 轮询完整流程尚未接完。
当前 MVP：
- test_mineru_token：轻量连通性探测（AI 设置页）
- parse_document_to_markdown：尝试创建解析任务；Token 缺失或 HTTP 失败时抛出可读错误，
  不阻塞 Markdown / 手动补录兜底路径。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

MINERU_API_ROOT = "https://mineru.net/api/v4"


class MineruError(Exception):
    """MinerU 调用失败（对用户可见文案）。"""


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


def parse_document_to_markdown(
    *,
    token: str,
    file_path: Path,
    model_version: str = "pipeline",
    timeout_sec: float = 30.0,
) -> str:
    """同步尝试 MinerU 解析。

    MVP 简化：请求 batch file-urls；若官方完整上传/轮询未就绪，则明确失败，
    让 Job 进入 FAILED，前端走 MD/补录。
    """
    if not token.strip():
        raise MineruError(
            "未配置 MinerU Token。请到「AI 设置」填写，或改用 Markdown 上传 / 手动补录。"
        )
    if not file_path.is_file():
        raise MineruError(f"待解析文件不存在: {file_path.name}")

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body = {
        "files": [{"name": file_path.name, "data_id": file_path.stem[:32]}],
        "model_version": model_version,
    }

    try:
        with httpx.Client(timeout=timeout_sec) as client:
            response = client.post(
                f"{MINERU_API_ROOT}/file-urls/batch",
                headers=headers,
                json=body,
            )
    except httpx.HTTPError as exc:
        raise MineruError(
            f"MinerU 网络错误（{type(exc).__name__}）。可改用 Markdown 上传或手动补录。"
        ) from exc

    if response.status_code in (401, 403):
        raise MineruError("MinerU Token 鉴权失败。请检查「AI 设置」中的 Token，或改用 Markdown / 手动补录。")

    if response.status_code >= 400:
        # 不把上游原文细节透传过多，避免泄露
        raise MineruError(
            f"MinerU 解析请求失败（HTTP {response.status_code}）。"
            "完整 batch 上传/轮询流程尚未接入；请改用 Markdown 上传或手动补录。"
            "（TODO: 实现官方文件上传 URL → PUT → 任务轮询 → 拉取 MD）"
        )

    # 即便 200，完整链路（上传文件 + 轮询结果）仍未实现
    logger.warning(
        "Mineru batch create returned %s but full upload/poll is TODO",
        response.status_code,
    )
    raise MineruError(
        "MinerU 已连通，但完整解析流水线尚未实现（TODO: 上传+轮询）。"
        "请改用 Markdown 上传或手动补录完成解析。"
    )
