"""契约守卫：/api/v1 下所有 JSON 信封路由必须绑定 response_model=ApiResponse[...]。"""

from __future__ import annotations

from fastapi.routing import APIRoute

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


def _api_routes() -> list[APIRoute]:
    return [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/api/v1")]


def test_json_routes_declare_api_response_model() -> None:
    missing = [
        f"{method} {route.path}"
        for route in _api_routes()
        for method in sorted(route.methods)
        if (method, route.path) not in _NON_JSON_ROUTES
        and not (
            route.response_model is not None
            and route.response_model.__name__.startswith("ApiResponse[")
        )
    ]
    assert not missing, "以下 JSON 路由未声明 response_model=ApiResponse[...]：\n" + "\n".join(missing)


def test_non_json_routes_do_not_claim_json_envelope() -> None:
    spec = app.openapi()
    for method, path in sorted(_NON_JSON_ROUTES):
        response = spec["paths"][path][method.lower()]["responses"]["200"]
        assert "application/json" not in response.get("content", {}), f"{method} {path}"


def test_allowlist_has_no_stale_entries() -> None:
    existing = {(m, r.path) for r in _api_routes() for m in r.methods}
    assert _NON_JSON_ROUTES <= existing
