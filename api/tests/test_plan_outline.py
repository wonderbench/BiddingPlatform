"""M4：规划/目录保存确认（不依赖真实 LLM）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.projects.models import Project
from app.domains.outline.handlers import handle_gen_outline
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.tree import nodes_from_llm_text
from app.domains.plan.handlers import handle_gen_plan
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.main import app
from app.models import Base
from app.domains.auth.enums import UserRole
from tests.auth_helpers import create_user, login_token


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    files_root = tmp_path / "files"
    files_root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _token(client: TestClient) -> str:
    password = "Passw0rd1"
    username = "worker_plan"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def _seed_parse(client: TestClient, headers: dict[str, str]) -> str:
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "M4 样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "道路养护", "summary": "一年期养护服务"},
            "markdown_text": "# 招标\n\n## 评分\n质量保证（6分）",
            "expected_revision": 1,
        },
    )
    client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    return project_id


def test_plan_save_and_confirm_without_llm(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)

    missing = client.get(f"/api/v1/projects/{project_id}/plan", headers=headers)
    assert missing.status_code == 404

    saved = client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={
            "content_md": "# 手动规划\n\n## 章节思路\n按评分项展开。",
            "catalog_style": "专业",
            "catalog_level": 4,
            "chapter_depths": {"0": 4, "1": 3},
            "expected_revision": 1,
        },
    )
    assert saved.status_code == 200
    body = saved.json()["data"]
    assert "章节思路" in body["content_md"]
    assert body["catalog_style"] == "专业"
    assert body["catalog_level"] == 4
    assert body["chapter_depths"] == {"0": 4, "1": 3}

    confirm = client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})
    assert confirm.status_code == 200
    assert confirm.json()["data"]["confirmed"] is True

    proj = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert proj.json()["data"]["current_step"] == "outline"


def test_plan_confirm_requires_override_for_unstructured(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    saved = client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "短手工稿", "expected_revision": 1},
    )
    assert saved.status_code == 200
    denied = client.post(
        f"/api/v1/projects/{project_id}/plan/confirm",
        headers=headers,
        json={},
    )
    assert denied.status_code == 400
    assert denied.json()["code"] == 40051
    ok = client.post(
        f"/api/v1/projects/{project_id}/plan/confirm",
        headers=headers,
        json={"acknowledge_plan_override": True},
    )
    assert ok.status_code == 200


def test_writing_manifest_and_draft_versions_are_contractual(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)

    manifest = client.get(
        f"/api/v1/projects/{project_id}/writing-manifest", headers=headers
    )
    assert manifest.status_code == 200
    data = manifest.json()["data"]
    assert data["project_id"] == project_id
    assert data["parse"]["id"] == project_id
    assert data["parse"]["revision"] == 1
    assert data["outline"]["revision"] == 1
    assert "parse:write" in data["available_actions"]

    missing_parse_version = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={"overview": {"title": "省略版本"}},
    )
    assert missing_parse_version.status_code == 422

    first = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={"overview": {"title": "保存后版本递增"}, "expected_revision": 1},
    )
    assert first.status_code == 200
    assert first.json()["data"]["revision"] == 2
    stale = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={"overview": {"title": "旧版本"}, "expected_revision": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == 40946

    missing_plan_version = client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "缺少版本"},
    )
    assert missing_plan_version.status_code == 422
    plan = client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "带版本保存", "expected_revision": 1},
    )
    assert plan.status_code == 200
    metadata_only = client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={
            "content_md": "带版本保存",
            "catalog_style": "专业",
            "expected_revision": plan.json()["data"]["revision"],
        },
    )
    assert metadata_only.status_code == 200
    assert metadata_only.json()["data"]["revision"] == plan.json()["data"]["revision"] + 1

    missing_outline_version = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={"nodes": []},
    )
    assert missing_outline_version.status_code == 422


def test_project_integration_token_is_scoped_revocable_and_single_project(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    invalid_scope = client.post(
        f"/api/v1/projects/{project_id}/integration-tokens",
        headers=headers,
        json={"name": "无效权限", "scopes": ["settings:write"]},
    )
    assert invalid_scope.status_code == 400
    created = client.post(
        f"/api/v1/projects/{project_id}/integration-tokens",
        headers=headers,
        json={
            "name": "Codex 本地客户端",
            "scopes": ["project:read", "job:read", "parse:read", "parse:write"],
            "expires_in_days": 7,
        },
    )
    assert created.status_code == 200
    token_data = created.json()["data"]
    assert token_data["token"].startswith("bp_it_")
    integration_headers = {"Authorization": f"Bearer {token_data['token']}"}

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        session.add(
            Job(
                id="job-public-result",
                type="export_docx",
                project_id=project_id,
                status="succeeded",
                payload_json="{}",
                result_json=json.dumps(
                    {
                        "export_id": "export-1",
                        "path": "C:/private/files/exports/export-1.docx",
                        "paths": ["C:/private/files/exports/export-1.docx"],
                        "nested": {"markdown_path": "projects/p1/source.md"},
                    }
                ),
            )
        )
        session.commit()
    finally:
        session.close()

    manifest = client.get(
        f"/api/v1/projects/{project_id}/writing-manifest", headers=integration_headers
    )
    assert manifest.status_code == 200
    job_public = client.get(
        f"/api/v1/projects/{project_id}/jobs/job-public-result",
        headers=integration_headers,
    )
    assert job_public.status_code == 200
    assert job_public.json()["data"]["result"] == {
        "export_id": "export-1",
        "nested": {},
    }
    saved = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=integration_headers,
        json={"overview": {"title": "集成草稿"}, "expected_revision": 1},
    )
    assert saved.status_code == 200
    forbidden_confirm = client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=integration_headers,
        json={},
    )
    assert forbidden_confirm.status_code == 403
    forbidden_save_confirm = client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=integration_headers,
        json={"content_md": "草稿", "confirmed": True, "expected_revision": 1},
    )
    assert forbidden_save_confirm.status_code == 403
    forbidden_settings = client.get("/api/v1/settings/providers", headers=integration_headers)
    assert forbidden_settings.status_code == 403
    forbidden_batch = client.patch(
        f"/api/v1/projects/{project_id}/chapters/batch",
        headers=integration_headers,
        json={"changes": [{"chapter_id": "chapter-1", "expected_version": 1}]},
    )
    assert forbidden_batch.status_code == 403
    forbidden_outline_download = client.get(
        f"/api/v1/projects/{project_id}/outline/download",
        headers=integration_headers,
    )
    assert forbidden_outline_download.status_code == 403
    forbidden_chapter_download = client.get(
        f"/api/v1/projects/{project_id}/chapters/chapter-1/download",
        headers=integration_headers,
    )
    assert forbidden_chapter_download.status_code == 403

    read_token = client.post(
        f"/api/v1/projects/{project_id}/integration-tokens",
        headers=headers,
        json={
            "name": "只读下载",
            "scopes": ["outline:read", "chapter:read"],
            "expires_in_days": 7,
        },
    )
    read_headers = {"Authorization": f"Bearer {read_token.json()['data']['token']}"}
    # 空目录/不存在章节按业务错误返回，证明路径已通过对应的只读 scope，而非默认拒绝。
    assert client.get(
        f"/api/v1/projects/{project_id}/outline/download", headers=read_headers
    ).status_code == 400
    assert client.get(
        f"/api/v1/projects/{project_id}/chapters/chapter-1/download", headers=read_headers
    ).status_code == 404

    other = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "另一项目", "biz_type": "道路工程"},
    )
    other_id = other.json()["data"]["id"]
    hidden = client.get(f"/api/v1/projects/{other_id}", headers=integration_headers)
    assert hidden.status_code == 404

    revoked = client.delete(
        f"/api/v1/projects/{project_id}/integration-tokens/{token_data['id']}",
        headers=headers,
    )
    assert revoked.status_code == 200
    assert client.get(
        f"/api/v1/projects/{project_id}/writing-manifest", headers=integration_headers
    ).status_code == 401


def test_terminology_check_is_read_only_and_industry_gated(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    applicable = client.post(
        f"/api/v1/projects/{project_id}/chapters/terminology-check",
        headers=headers,
        json={},
    )
    assert applicable.status_code == 200
    assert applicable.json()["data"]["applicable"] is True
    assert applicable.json()["data"]["enabled"] is False
    assert applicable.json()["data"]["hit_count"] == 0

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        project.biz_type = "其他"
        session.commit()
    finally:
        session.close()
    not_applicable = client.post(
        f"/api/v1/projects/{project_id}/chapters/terminology-check",
        headers=headers,
        json={},
    )
    assert not_applicable.status_code == 200
    assert not_applicable.json()["data"]["applicable"] is False


def test_outline_save_and_confirm_without_llm(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要", "expected_revision": 1},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})

    put = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章 养护质量", "level": 1, "target_words": 3000, "sort": 0},
                {
                    "title": "第一节 清扫保洁",
                    "level": 2,
                    "target_words": 1200,
                    "sort": 1,
                    "parent_id": None,
                },
            ],
            "expected_revision": 1,
        },
    )
    assert put.status_code == 200
    assert len(put.json()["data"]["nodes"]) >= 1

    got = client.get(f"/api/v1/projects/{project_id}/outline", headers=headers)
    assert got.status_code == 200

    confirm = client.post(
        f"/api/v1/projects/{project_id}/outline/confirm",
        headers=headers,
        json={"word_length_mode": "fixed", "segment_word_count": 900},
    )
    assert confirm.status_code == 200
    body = confirm.json()["data"]
    assert body["confirmed"] is True
    assert body.get("job_id") in (None, "")
    assert body.get("nodes")

    after = client.get(f"/api/v1/projects/{project_id}/outline", headers=headers)
    assert after.status_code == 200

    def _walk(items: list) -> list:
        out: list = []
        for n in items:
            kids = n.get("children") or []
            if kids:
                out.extend(_walk(kids))
            else:
                out.append(n)
        return out

    leaves = _walk(after.json()["data"]["nodes"])
    assert leaves
    assert all(n["target_words"] == 900 for n in leaves)

    proj = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert proj.json()["data"]["current_step"] == "write"


def test_outline_smart_confirm_job_then_advance(client: TestClient) -> None:
    """smart：confirm 只入队；同库 handler 落字数后才 WRITE。"""
    from app.domains.jobs.enums import JobStatus
    from app.domains.outline.handlers import handle_alloc_word_length

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要", "expected_revision": 1},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章", "level": 1, "target_words": 0, "sort": 0},
                {"title": "第一节", "level": 2, "target_words": 0, "sort": 1},
            ],
            "expected_revision": 1,
        },
    )

    confirm = client.post(
        f"/api/v1/projects/{project_id}/outline/confirm",
        headers=headers,
        json={"word_length_mode": "smart"},
    )
    assert confirm.status_code == 200
    data = confirm.json()["data"]
    assert data["confirmed"] is False
    assert data["job_id"]
    assert client.get(f"/api/v1/projects/{project_id}", headers=headers).json()["data"]["current_step"] == "outline"

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        job = session.get(Job, data["job_id"])
        assert job is not None
        assert job.type == "alloc_word_length"
        result = handle_alloc_word_length(session, job, ExecutionClaim.from_job(job))
        assert result["leaf_count"] >= 1
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    finally:
        session.close()

    proj = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert proj.json()["data"]["current_step"] == "write"
    job_pub = client.get(f"/api/v1/jobs/{data['job_id']}", headers=headers)
    assert job_pub.status_code == 200
    assert job_pub.json()["data"]["status"] == JobStatus.SUCCEEDED.value


def _admin_headers(client: TestClient) -> dict[str, str]:
    password = "Passw0rd1"
    username = "admin_plan"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.ADMIN.value, password=password)
    finally:
        session.close()
    return {"Authorization": f"Bearer {login_token(client, username, password)}"}


def test_gen_plan_job_with_fake_llm(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def _pad(seed: str, n: int) -> str:
        unit = seed + "本方案结合招文范围、期限与评分要点展开实施安排。"
        out = seed
        while len(out) < n:
            out += unit
        return out[:n]

    sections_json = json.dumps(
        {
            "sections": [
                {
                    "key": "overall",
                    "title": "一、项目总体认知与响应",
                    "body": _pad("AI 规划总体认知。", 700),
                    "target_chars": 700,
                },
                {
                    "key": "path",
                    "title": "二、总体实施或服务路径",
                    "body": _pad("实施路径说明。", 600),
                    "target_chars": 600,
                },
                {
                    "key": "org",
                    "title": "三、组织与职责",
                    "body": _pad("组织与职责说明。", 500),
                    "target_chars": 500,
                },
            ]
        },
        ensure_ascii=False,
    )

    def fake_chat(**kwargs: object) -> LlmResult:
        return LlmResult(
            content=sections_json,
            usage=LlmUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        )

    def fake_chat_stream(**kwargs: object) -> LlmResult:
        content = "# AI 规划\n\n自动生成段落。"
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta(content)
        return LlmResult(
            content=content,
            usage=LlmUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        )

    # v6 CURRENT 走非流式 chat；保留 stream mock 兼容显式 v5
    monkeypatch.setattr(openai_compat, "chat", fake_chat)
    monkeypatch.setattr(openai_compat, "chat_stream", fake_chat_stream)

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)

    # 配置 provider + 默认模型（管理端）
    admin_headers = _admin_headers(client)
    provider = client.post(
        "/api/v1/settings/providers",
        headers=admin_headers,
        json={
            "name": "DeepSeek",
            "protocol": "openai",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test-key",
        },
    )
    pid = provider.json()["data"]["id"]
    model = client.post(
        f"/api/v1/settings/providers/{pid}/models",
        headers=admin_headers,
        json={"model_id": "deepseek-chat", "display_name": "Chat"},
    )
    mid = model.json()["data"]["id"]
    client.put(
        "/api/v1/settings/defaults",
        headers=headers,
        json={"plan_model": f"{pid}:{mid}", "write_model": f"{pid}:{mid}"},
    )

    started = client.post(
        f"/api/v1/projects/{project_id}/plan/generate",
        headers=headers,
        json={},
    )
    assert started.status_code == 200
    job_id = started.json()["data"]["job_id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_gen_plan(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    finally:
        session.close()

    plan = client.get(f"/api/v1/projects/{project_id}/plan", headers=headers)
    assert plan.status_code == 200
    md = plan.json()["data"]["content_md"]
    assert "项目规划方案" in md
    assert "总体认知" in md
    assert "AI 规划总体认知" in md


def test_nodes_from_llm_json() -> None:
    raw = """```json
[{"title":"第一章","level":1},{"title":"第一节","level":2}]
```"""
    nodes = nodes_from_llm_text("p1", raw, lambda x: None)
    assert len(nodes) == 2
    assert nodes[1].parent_id == nodes[0].id


def test_gen_outline_job_persists_score_refs(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    score_id = "score-outline-a"
    captured_messages: list = []

    def fake_chat_stream(**kwargs: object) -> LlmResult:
        captured_messages.append(kwargs.get("messages"))
        # chapter_count 默认按 8 估 → node_count_budget=(64,176)；凑足下限
        nodes = [
            {
                "node_key": "n1",
                "parent_key": None,
                "title": "第一章 质量",
                "level": 1,
                "score_refs": [score_id],
            },
            {
                "node_key": "n2",
                "parent_key": "n1",
                "title": "第一节 方案",
                "level": 2,
                "score_refs": [score_id],
            },
        ]
        for i in range(3, 65):
            nodes.append(
                {
                    "node_key": f"n{i}",
                    "parent_key": "n1",
                    "title": f"补充节 {i}",
                    "level": 2,
                    "score_refs": [],
                }
            )
        body = json.dumps({"nodes": nodes}, ensure_ascii=False)
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta(body)
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_chat_stream)

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "scores": [
                {
                    "id": score_id,
                    "name": "质量保证",
                    "points": 6,
                    "detail": "养护质量保障方案",
                },
                {
                    "id": "score-outline-b",
                    "name": "安全措施",
                    "points": 4,
                    "detail": "安全组织与应急",
                },
            ],
            "expected_revision": 1,
        },
    )
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "按评分项展开目录。", "expected_revision": 1},
    )

    admin_headers = _admin_headers(client)
    provider = client.post(
        "/api/v1/settings/providers",
        headers=admin_headers,
        json={
            "name": "DeepSeek",
            "protocol": "openai",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test-key",
        },
    )
    pid = provider.json()["data"]["id"]
    model = client.post(
        f"/api/v1/settings/providers/{pid}/models",
        headers=admin_headers,
        json={"model_id": "deepseek-v4-flash", "display_name": "Flash"},
    )
    mid = model.json()["data"]["id"]
    client.put(
        "/api/v1/settings/defaults",
        headers=headers,
        json={"plan_model": f"{pid}:{mid}", "write_model": f"{pid}:{mid}"},
    )

    started = client.post(
        f"/api/v1/projects/{project_id}/outline/generate",
        headers=headers,
        json={},
    )
    assert started.status_code == 200
    job_id = started.json()["data"]["job_id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_gen_outline(session, job, ExecutionClaim.from_job(job))
        assert "unmapped_score_ids" in result
        assert "score-outline-b" in result["unmapped_score_ids"]

        flat = OutlineRepository(session).list_flat(project_id)
        refs = {score_id}
        for node in flat:
            loaded = OutlineRepository.loads_score_refs(node.score_refs_json)
            if loaded:
                assert loaded == [score_id]
        assert len(flat) >= 2
    finally:
        session.close()

    prompt_blob = " ".join(
        m.content for batch in captured_messages if batch for m in batch if hasattr(m, "content")
    )
    assert "score_refs" in prompt_blob or "评分" in prompt_blob
