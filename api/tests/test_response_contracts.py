"""契约守卫：/api/v1 下所有 JSON 信封路由必须绑定 response_model=ApiResponse[...]。"""

from __future__ import annotations

from app.main import app

# 流式 / 文件下载路由：不返回 JSON 信封，OpenAPI 中以文件或 SSE 媒体类型声明
_NON_JSON_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/projects/{project_id}/outline/download"),
        ("GET", "/api/v1/projects/{project_id}/chapters/{chapter_id}/download"),
        ("GET", "/api/v1/exports/{export_id}/download"),
        ("GET", "/api/v1/audit/projects/{project_id}/report/docx"),
        ("GET", "/api/v1/images/images/{image_id}/file"),
        ("GET", "/api/v1/enterprise/assets/file"),
        ("GET", "/api/v1/jobs/{job_id}/events"),
    }
)


def _api_operations() -> dict[tuple[str, str], dict]:
    """从 OpenAPI 取全部 /api/v1 操作（FastAPI 0.16x 起 include_router 为惰性，app.routes 不再展开）。"""
    paths = app.openapi()["paths"]
    return {
        (method.upper(), path): op
        for path, ops in paths.items()
        if path.startswith("/api/v1")
        for method, op in ops.items()
    }


def _declares_envelope(op: dict) -> bool:
    schema = op["responses"]["200"].get("content", {}).get("application/json", {}).get("schema", {})
    return schema.get("$ref", "").startswith("#/components/schemas/ApiResponse_")


def test_json_routes_declare_api_response_model() -> None:
    missing = [
        f"{method} {path}"
        for (method, path), op in sorted(_api_operations().items())
        if (method, path) not in _NON_JSON_ROUTES and not _declares_envelope(op)
    ]
    assert not missing, "以下 JSON 路由未声明 response_model=ApiResponse[...]：\n" + "\n".join(missing)


def test_non_json_routes_do_not_claim_json_envelope() -> None:
    spec = app.openapi()
    for method, path in sorted(_NON_JSON_ROUTES):
        response = spec["paths"][path][method.lower()]["responses"]["200"]
        assert "application/json" not in response.get("content", {}), f"{method} {path}"


def test_allowlist_has_no_stale_entries() -> None:
    assert _NON_JSON_ROUTES <= set(_api_operations())
