"""MinerU HTTP 适配器（精准解析 API v4）。

流程：申请 batch 上传 URL → PUT 原件 → 轮询 batch 结果 → 下载 Zip 提取 full.md。
"""

from __future__ import annotations

import logging
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.integrations.net import describe_connect_error

logger = logging.getLogger(__name__)

MINERU_API_ROOT = "https://mineru.net/api/v4"

# 轮询：官方建议约 5s 间隔，整体不超过约 10 分钟
DEFAULT_POLL_INTERVAL_SEC = 5.0
DEFAULT_POLL_TIMEOUT_SEC = 600.0
DEFAULT_REQUEST_TIMEOUT_SEC = 120.0
# 结果 Zip 上限，防止异常大包占满内存
MAX_RESULT_ZIP_BYTES = 200 * 1024 * 1024
# 解压后 Markdown 上限
MAX_MD_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
# 瞬时网络错误有限重试
_HTTP_RETRY_MAX = 3
_HTTP_RETRY_BACKOFF_SEC = 1.5

_DONE_STATES = frozenset({"done", "success", "succeeded", "completed"})
_FAILED_STATES = frozenset({"failed", "error"})
_PENDING_STATES = frozenset(
    {
        "waiting-file",
        "pending",
        "running",
        "processing",
        "converting",
        "queued",
    }
)


class MineruError(Exception):
    """MinerU 调用失败（对用户可见文案）。"""


def _auth_headers(token: str, *, json_body: bool = True) -> dict[str, str]:
    headers: dict[str, str] = {"Authorization": f"Bearer {token.strip()}"}
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _check_api_code(payload: dict[str, Any], context: str) -> None:
    code = payload.get("code", 0)
    if code not in (0, "0", None):
        msg = payload.get("msg") or payload.get("message") or "未知错误"
        raise MineruError(f"MinerU {context}失败：{msg}")


def _resolve_upload_url(entry: str | dict[str, Any]) -> str:
    if isinstance(entry, dict):
        return str(entry.get("url") or entry.get("file_url") or "").strip()
    return str(entry).strip()


def _normalize_extract_results(data: dict[str, Any]) -> list[dict[str, Any]]:
    raw = data.get("extract_result")
    if raw is None:
        return []
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _pick_extract_result(
    results: list[dict[str, Any]],
    *,
    file_name: str,
    data_id: str,
) -> dict[str, Any] | None:
    if not results:
        return None
    if len(results) == 1:
        return results[0]
    for item in results:
        if item.get("file_name") == file_name or item.get("data_id") == data_id:
            return item
    return results[0]


def _markdown_from_zip_file(zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            norm = Path(name)
            if norm.is_absolute() or ".." in norm.parts:
                raise MineruError("MinerU 结果包路径异常，已拒绝解压。")
        names = zf.namelist()
        candidates = [n for n in names if n.endswith("full.md") and not n.startswith("__")]
        if not candidates:
            candidates = [
                n
                for n in names
                if n.lower().endswith(".md") and "layout" not in n.lower()
            ]
        if not candidates:
            raise MineruError(
                "MinerU 结果包中未找到 Markdown（full.md）。请改用 Markdown 上传或手动补录。"
            )
        candidates.sort(key=lambda p: (p.count("/"), len(p)))
        chosen = candidates[0]
        info = zf.getinfo(chosen)
        if info.file_size > MAX_MD_UNCOMPRESSED_BYTES:
            raise MineruError(
                f"MinerU Markdown 过大（>{MAX_MD_UNCOMPRESSED_BYTES // (1024 * 1024)}MB），已拒绝解压。"
                "请改用 Markdown 上传或手动补录。"
            )
        raw = zf.read(chosen)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")


def _markdown_from_zip(zip_bytes: bytes) -> str:
    """从 MinerU 结果 Zip 中读取 full.md（可能在子目录）。"""
    if len(zip_bytes) > MAX_RESULT_ZIP_BYTES:
        raise MineruError(
            f"MinerU 结果包过大（>{MAX_RESULT_ZIP_BYTES // (1024 * 1024)}MB），已拒绝下载解压。"
            "请改用 Markdown 上传或手动补录。"
        )
    handle = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    path = Path(handle.name)
    try:
        handle.write(zip_bytes)
        handle.close()
        return _markdown_from_zip_file(path)
    finally:
        path.unlink(missing_ok=True)


async def test_mineru_token(token: str, timeout_sec: float = 10.0) -> tuple[bool, str, int | None]:
    if not token.strip():
        return False, "Token 不能为空", None

    start = time.perf_counter()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=timeout_sec, trust_env=False) as client:
            # 轻量探测：无业务 payload 时通常 4xx，可区分网络与鉴权
            response = await client.post(
                f"{MINERU_API_ROOT}/file-urls/batch",
                headers=headers,
                json={},
            )
    except httpx.HTTPError as exc:
        return False, f"网络错误: {describe_connect_error(exc)}", None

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
    poll_timeout_sec: float = DEFAULT_POLL_TIMEOUT_SEC,
    poll_interval_sec: float = DEFAULT_POLL_INTERVAL_SEC,
    request_timeout_sec: float = DEFAULT_REQUEST_TIMEOUT_SEC,
    _transport: httpx.BaseTransport | None = None,
) -> str:
    """同步完成 MinerU 精准解析，返回 Markdown 正文。"""
    if not token.strip():
        raise MineruError(
            "未配置 MinerU Token。请到「AI 设置」填写，或改用 Markdown 上传 / 手动补录。"
        )
    if not file_path.is_file():
        raise MineruError(f"待解析文件不存在: {file_path.name}")

    data_id = file_path.stem[:32] or "file"
    body = {
        "files": [{"name": file_path.name, "data_id": data_id}],
        "model_version": model_version,
    }
    headers = _auth_headers(token)

    timeout = httpx.Timeout(request_timeout_sec)
    client_kwargs: dict[str, Any] = {"timeout": timeout, "trust_env": False}
    if _transport is not None:
        client_kwargs["transport"] = _transport

    try:
        with httpx.Client(**client_kwargs) as client:
            # 1) 申请上传 URL
            response = client.post(
                f"{MINERU_API_ROOT}/file-urls/batch",
                headers=headers,
                json=body,
            )
            if response.status_code in (401, 403):
                raise MineruError(
                    "MinerU Token 鉴权失败。请检查「AI 设置」中的 Token，或改用 Markdown / 手动补录。"
                )
            if response.status_code >= 400:
                raise MineruError(
                    f"MinerU 申请上传链接失败（HTTP {response.status_code}）。"
                    "请稍后重试，或改用 Markdown 上传 / 手动补录。"
                )

            try:
                batch_payload = response.json()
            except ValueError as exc:
                raise MineruError("MinerU 返回非 JSON，无法继续解析。") from exc
            if not isinstance(batch_payload, dict):
                raise MineruError("MinerU 申请上传链接响应格式异常。")
            _check_api_code(batch_payload, "申请上传链接")

            data = batch_payload.get("data") or {}
            if not isinstance(data, dict):
                raise MineruError("MinerU 申请上传链接缺少 data 字段。")
            batch_id = str(data.get("batch_id") or "").strip()
            file_urls_raw = data.get("file_urls") or []
            if not batch_id or not isinstance(file_urls_raw, list) or not file_urls_raw:
                raise MineruError(
                    "MinerU 未返回 batch_id 或上传链接。请稍后重试，或改用 Markdown / 手动补录。"
                )

            upload_url = _resolve_upload_url(file_urls_raw[0])
            if not upload_url:
                raise MineruError("MinerU 上传链接为空，无法上传文件。")

            # 2) PUT 原件到 OSS 签名 URL（流式上传，避免整文件进内存）
            file_size = file_path.stat().st_size
            with file_path.open("rb") as fh:
                upload_resp = client.put(
                    upload_url,
                    content=fh,
                    headers={"Content-Length": str(file_size)},
                )
            if upload_resp.status_code >= 400:
                raise MineruError(
                    f"MinerU 文件上传失败（HTTP {upload_resp.status_code}）。"
                    "请检查文件格式与大小（≤200MB），或改用 Markdown 上传。"
                )

            # 3) 轮询 batch 结果
            poll_url = (
                f"{MINERU_API_ROOT}/extract-results/batch/{quote(batch_id, safe='')}"
            )
            deadline = time.monotonic() + poll_timeout_sec
            full_zip_url: str | None = None

            while time.monotonic() < deadline:
                time.sleep(poll_interval_sec)
                poll_resp = client.get(poll_url, headers=headers)
                if poll_resp.status_code in (401, 403):
                    raise MineruError("MinerU Token 鉴权失败（轮询阶段）。")
                if poll_resp.status_code >= 400:
                    raise MineruError(
                        f"MinerU 查询解析进度失败（HTTP {poll_resp.status_code}）。"
                    )

                try:
                    poll_payload = poll_resp.json()
                except ValueError as exc:
                    raise MineruError("MinerU 轮询返回非 JSON。") from exc
                if not isinstance(poll_payload, dict):
                    continue
                _check_api_code(poll_payload, "查询解析进度")

                poll_data = poll_payload.get("data") or {}
                if not isinstance(poll_data, dict):
                    continue
                results = _normalize_extract_results(poll_data)
                item = _pick_extract_result(
                    results, file_name=file_path.name, data_id=data_id
                )
                if item is None:
                    continue

                state = str(item.get("state") or "").lower()
                if state in _FAILED_STATES:
                    err_msg = item.get("err_msg") or item.get("error") or "解析失败"
                    raise MineruError(f"MinerU 解析失败：{err_msg}")
                if state in _DONE_STATES:
                    full_zip_url = str(item.get("full_zip_url") or "").strip()
                    if not full_zip_url:
                        raise MineruError(
                            "MinerU 解析已完成但未提供结果下载链接。请改用 Markdown 上传。"
                        )
                    break
                if state and state not in _PENDING_STATES:
                    logger.debug("MinerU 未知状态 %s，继续轮询", state)

            if not full_zip_url:
                raise MineruError(
                    f"MinerU 解析超时（已等待 {int(poll_timeout_sec)} 秒）。"
                    "请稍后重试，或改用 Markdown 上传 / 手动补录。"
                )

            # 4) 流式下载 Zip 到临时文件再解压（有限重试 + 大小上限）
            zip_path: Path | None = None
            last_http_err: Exception | None = None
            for attempt in range(_HTTP_RETRY_MAX):
                handle = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
                zip_path = Path(handle.name)
                handle.close()
                try:
                    written = 0
                    with client.stream("GET", full_zip_url) as zip_resp:
                        if zip_resp.status_code >= 400:
                            raise MineruError(
                                f"MinerU 结果下载失败（HTTP {zip_resp.status_code}）。"
                            )
                        content_len = zip_resp.headers.get("content-length")
                        if (
                            content_len
                            and content_len.isdigit()
                            and int(content_len) > MAX_RESULT_ZIP_BYTES
                        ):
                            raise MineruError(
                                f"MinerU 结果包过大（Content-Length>{MAX_RESULT_ZIP_BYTES // (1024 * 1024)}MB），已拒绝。"
                                "请改用 Markdown 上传或手动补录。"
                            )
                        with zip_path.open("wb") as out:
                            for chunk in zip_resp.iter_bytes(1024 * 1024):
                                written += len(chunk)
                                if written > MAX_RESULT_ZIP_BYTES:
                                    raise MineruError(
                                        f"MinerU 结果包过大（>{MAX_RESULT_ZIP_BYTES // (1024 * 1024)}MB），已拒绝。"
                                        "请改用 Markdown 上传或手动补录。"
                                    )
                                out.write(chunk)
                    last_http_err = None
                    try:
                        return _markdown_from_zip_file(zip_path)
                    finally:
                        zip_path.unlink(missing_ok=True)
                        zip_path = None
                except MineruError:
                    if zip_path is not None:
                        zip_path.unlink(missing_ok=True)
                    raise
                except httpx.HTTPError as exc:
                    last_http_err = exc
                    if zip_path is not None:
                        zip_path.unlink(missing_ok=True)
                        zip_path = None
                    if attempt + 1 >= _HTTP_RETRY_MAX:
                        break
                    time.sleep(_HTTP_RETRY_BACKOFF_SEC * (attempt + 1))
            raise MineruError(
                f"MinerU 结果下载网络错误（{describe_connect_error(last_http_err) if last_http_err else 'unknown'}）。"
                "可改用 Markdown 上传或手动补录。"
            ) from last_http_err

    except MineruError:
        raise
    except httpx.HTTPError as exc:
        raise MineruError(
            f"MinerU 网络错误（{describe_connect_error(exc)}）。可改用 Markdown 上传或手动补录。"
        ) from exc
