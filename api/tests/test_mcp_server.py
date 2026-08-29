"""STDIO MCP 的工具与 HTTP 权限边界。"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys

import httpx
import pytest

pytest.importorskip("mcp")
from mcp import Client, StdioServerParameters, stdio_client

from app.mcp_server import INSTRUCTIONS, McpConfig, create_server


def test_mcp_tools_only_call_project_rest_endpoints() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/plan") and request.method == "PUT":
            return httpx.Response(409, json={"code": 40941, "message": "规划版本已变化", "data": None})
        if request.url.path.endswith("/chapters/batch") and request.method == "PATCH":
            return httpx.Response(
                200,
                json={"code": 0, "message": "ok", "data": {"chapters": [{"id": "chapter-1", "version": 2}]}},
            )
        return httpx.Response(200, json={"code": 0, "message": "ok", "data": {"revision": 3}})

    server = create_server(
        McpConfig("http://platform.test/api/v1", "project-1", "bp_it_secret"),
        transport=httpx.MockTransport(handler),
    )
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert {"get_project_manifest", "get_source_markdown", "save_parse_result", "save_plan", "save_outline", "get_chapter", "save_chapter", "preview_chapter_batch", "apply_chapter_batch", "get_job"} <= names
    assert len(INSTRUCTIONS) < 512

    result = asyncio.run(server.call_tool("save_plan", {"content_md": "草稿", "expected_revision": 2, "options": {"confirmed": True}}))
    assert result.structured_content == {"ok": False, "status": 409, "code": 40941, "message": "规划版本已变化"}
    assert calls[-1].url.path == "/api/v1/projects/project-1/plan"
    assert json.loads(calls[-1].content) == {"content_md": "草稿", "expected_revision": 2}
    assert calls[-1].headers["authorization"] == "Bearer bp_it_secret"

    batch = asyncio.run(
        server.call_tool(
            "apply_chapter_batch",
            {"changes": [{"chapter_id": "chapter-1", "expected_version": 1, "content_md": "批量草稿"}]},
        )
    )
    assert batch.structured_content == {
        "ok": True,
        "data": {"chapters": [{"id": "chapter-1", "version": 2}]},
    }
    assert calls[-1].url.path == "/api/v1/projects/project-1/chapters/batch"
    assert json.loads(calls[-1].content) == {
        "changes": [{"chapter_id": "chapter-1", "expected_version": 1, "content_md": "批量草稿"}]
    }


def test_mcp_stdio_handshake_lists_tools() -> None:
    async def connect() -> set[str]:
        api_root = Path(__file__).resolve().parents[1]
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server", "--base-url", "http://platform.test/api/v1", "--project-id", "project-1"],
            cwd=api_root,
            env={**os.environ, "BIDDING_PLATFORM_TOKEN": "bp_it_test"},
        )
        async with Client(stdio_client(params)) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert "get_project_manifest" in asyncio.run(connect())
