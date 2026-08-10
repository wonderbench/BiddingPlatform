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
        },
    )
    assert saved.status_code == 200
    body = saved.json()["data"]
    assert "章节思路" in body["content_md"]
    assert body["catalog_style"] == "专业"
    assert body["catalog_level"] == 4
    assert body["chapter_depths"] == {"0": 4, "1": 3}

    confirm = client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={})
    assert confirm.status_code == 200
    assert confirm.json()["data"]["confirmed"] is True

    proj = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert proj.json()["data"]["current_step"] == "outline"


def test_outline_save_and_confirm_without_llm(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_parse(client, headers)
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要"},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={})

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
            ]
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
        json={"content_md": "规划摘要"},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={})
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章", "level": 1, "target_words": 0, "sort": 0},
                {"title": "第一节", "level": 2, "target_words": 0, "sort": 1},
            ]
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
        },
    )
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "按评分项展开目录。"},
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
