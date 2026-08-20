"""本地 STDIO MCP：只经受控 REST 访问写标草稿。"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from typing import Any

import httpx
from mcp.server import MCPServer


INSTRUCTIONS = (
    "平台是唯一权威源；所有写入只是草稿。先读 manifest 与版本；不得确认、删除或回退。"
    "发生 409 时重新读取并展示差异，禁止静默覆盖。大正文按章或游标读取，图片 URL 保持平台路径。"
)


@dataclass(frozen=True)
class McpConfig:
    base_url: str
    project_id: str
    token: str


class PlatformApiClient:
    """MCP 的唯一业务出口；不导入服务层、仓储、SQLite 或文件目录。"""

    def __init__(self, config: McpConfig, *, transport: httpx.BaseTransport | None = None) -> None:
        self._config = config
        self._client = httpx.Client(
            base_url=config.base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {config.token}",
                "Accept": "application/json",
                "X-Client-Name": "bidding-platform-mcp",
            },
            timeout=20.0,
            transport=transport,
            trust_env=False,
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            response = self._client.request(method, path, params=params, json=payload)
        except httpx.HTTPError as exc:
            return {"ok": False, "status": 0, "code": "network_error", "message": str(exc)}
        try:
            envelope = response.json()
        except ValueError:
            envelope = {}
        if not response.is_success or envelope.get("code") != 0:
            return {
                "ok": False,
                "status": response.status_code,
                "code": envelope.get("code", "http_error"),
                "message": envelope.get("message") or response.reason_phrase,
            }
        return {"ok": True, "data": envelope.get("data")}


def create_server(config: McpConfig, *, transport: httpx.BaseTransport | None = None) -> MCPServer:
    api = PlatformApiClient(config, transport=transport)
    project = f"/projects/{config.project_id}"
    server = MCPServer(
        "bidding-platform",
        title="标书 AI 草稿协同",
        instructions=INSTRUCTIONS,
        version="0.1.0",
    )

    def preview_batch(changes: list[dict[str, Any]]) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        all_current = True
        for change in changes:
            chapter_id = str(change.get("chapter_id") or "")
            expected_version = change.get("expected_version")
            current = api.request("GET", f"{project}/chapters/{chapter_id}")
            if not current.get("ok"):
                all_current = False
                items.append({"chapter_id": chapter_id, "status": "unavailable", "error": current})
                continue
            data = current.get("data") or {}
            current_version = data.get("version")
            content = str(change.get("content_md") or "")
            matches = current_version == expected_version
            all_current = all_current and matches
            items.append(
                {
                    "chapter_id": chapter_id,
                    "status": "ready" if matches else "version_conflict",
                    "expected_version": expected_version,
                    "current_version": current_version,
                    "current_chars": len(str(data.get("content_md") or "")),
                    "next_chars": len(content),
                }
            )
        return {"ok": all_current, "data": {"items": items}}

    @server.tool(description="读取当前项目四步骤状态、稳定 ID、版本和可用动作。")
    def get_project_manifest() -> dict[str, Any]:
        return api.request("GET", f"{project}/writing-manifest")

    @server.tool(description="读取当前解析结果，不返回服务器文件路径。")
    def get_parse_result() -> dict[str, Any]:
        return api.request("GET", f"{project}/parse-result")

    @server.tool(description="按游标读取当前解析 Markdown，避免一次载入大正文。")
    def get_source_markdown(cursor: int = 0, max_chars: int = 50_000) -> dict[str, Any]:
        return api.request("GET", f"{project}/parse-result/markdown", params={"cursor": cursor, "max_chars": max_chars})

    @server.tool(description="携带 expected_revision 保存解析草稿；不可确认解析步骤。")
    def save_parse_result(expected_revision: int, patch: dict[str, Any]) -> dict[str, Any]:
        return api.request("PATCH", f"{project}/parse-result", payload={**patch, "expected_revision": expected_revision})

    @server.tool(description="读取写作规划及其 revision。")
    def get_plan() -> dict[str, Any]:
        return api.request("GET", f"{project}/plan")

    @server.tool(description="携带 expected_revision 保存写作规划草稿；不可确认规划。")
    def save_plan(content_md: str, expected_revision: int, options: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {"content_md": content_md, "expected_revision": expected_revision, **(options or {})}
        payload.pop("confirmed", None)
        return api.request("PUT", f"{project}/plan", payload=payload)

    @server.tool(description="读取目录树及其 revision。")
    def get_outline() -> dict[str, Any]:
        return api.request("GET", f"{project}/outline")

    @server.tool(description="携带 expected_revision 保存目录草稿；不可确认目录。")
    def save_outline(nodes: list[dict[str, Any]], expected_revision: int) -> dict[str, Any]:
        return api.request("PUT", f"{project}/outline", payload={"nodes": nodes, "expected_revision": expected_revision})

    @server.tool(description="按摘要读取章节；需要正文时再调用 get_chapter。")
    def list_chapters() -> dict[str, Any]:
        return api.request("GET", f"{project}/chapters", params={"summary": "true"})

    @server.tool(description="按稳定章节 ID 读取正文和 version。")
    def get_chapter(chapter_id: str) -> dict[str, Any]:
        return api.request("GET", f"{project}/chapters/{chapter_id}")

    @server.tool(description="携带 expected_version 保存单章草稿。")
    def save_chapter(chapter_id: str, expected_version: int, content_md: str, status: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"expected_version": expected_version, "content_md": content_md}
        if status is not None:
            payload["status"] = status
        return api.request("PATCH", f"{project}/chapters/{chapter_id}", payload=payload)

    @server.tool(description="无状态预览多章节回推；只读取当前版本，不改变平台数据。")
    def preview_chapter_batch(changes: list[dict[str, Any]]) -> dict[str, Any]:
        return preview_batch(changes)

    @server.tool(description="先复核每章 expected_version，再逐章保存草稿；任一预检冲突时零写入。")
    def apply_chapter_batch(changes: list[dict[str, Any]]) -> dict[str, Any]:
        preview = preview_batch(changes)
        if not preview["ok"]:
            return preview
        results: list[dict[str, Any]] = []
        for change in changes:
            chapter_id = str(change["chapter_id"])
            payload: dict[str, Any] = {
                "expected_version": change["expected_version"],
                "content_md": str(change.get("content_md") or ""),
            }
            if change.get("status") is not None:
                payload["status"] = change["status"]
            saved = api.request("PATCH", f"{project}/chapters/{chapter_id}", payload=payload)
            results.append({"chapter_id": chapter_id, **saved})
            if not saved.get("ok"):
                return {"ok": False, "data": {"items": results}}
        return {"ok": True, "data": {"items": results}}

    @server.tool(description="查询当前项目内一个 Job；无 job:read 时由 API 返回 403。")
    def get_job(job_id: str) -> dict[str, Any]:
        return api.request("GET", f"{project}/jobs/{job_id}")

    return server


def _parse_args() -> McpConfig:
    parser = argparse.ArgumentParser(description="标书 AI 本地 STDIO MCP")
    parser.add_argument("--base-url", required=True, help="平台 API 根路径，例如 http://127.0.0.1:8000/api/v1")
    parser.add_argument("--project-id", required=True, help="与项目令牌绑定的项目 ID")
    args = parser.parse_args()
    token = os.environ.get("BIDDING_PLATFORM_TOKEN", "").strip()
    if not token:
        parser.error("缺少 BIDDING_PLATFORM_TOKEN 环境变量")
    return McpConfig(base_url=args.base_url, project_id=args.project_id, token=token)


def main() -> None:
    create_server(_parse_args()).run(transport="stdio")


if __name__ == "__main__":
    main()
