"""评分项归一化与上下文拼装（不依赖真实 LLM）。"""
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
from app.domains.parse.score_items import (
    format_scores_for_prompt,
    has_usable_scores,
    normalize_score_items,
)
from app.domains.plan.context import build_parse_context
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


def test_normalize_text_blob_not_dropped() -> None:
    items = normalize_score_items([{"text": "第12项 冬季施工措施（4分）\n细则若干"}])
    assert len(items) == 1
    assert "冬季" in items[0]["name"] or "第12项" in items[0]["name"]
    assert items[0]["detail"]
    assert items[0]["points"] == 4
    assert has_usable_scores(items)
    block = format_scores_for_prompt(items, with_ids=True)
    assert items[0]["id"] in block
    assert "冬季" in block or "第12项" in block
    assert "4" in block


def test_patch_text_blob_enters_parse_context(client: TestClient) -> None:
    password = "Passw0rd1"
    username = "worker_score"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(client, username, password)}"}

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "评分链路", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]

    patched = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "养护", "summary": "一年期"},
            # 旧前端形态：整段 text blob
            "scores": [{"text": "质量保证措施（6分）\n方案完整得 6 分"}],
            "expected_revision": 1,
        },
    )
    assert patched.status_code == 200
    scores = patched.json()["data"]["scores"]
    assert isinstance(scores, list) and scores
    assert scores[0]["name"]
    assert scores[0]["id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    db: Session = SessionLocal()
    try:
        ctx = build_parse_context(db, project_id, md_limit=100)
    finally:
        db.close()
    assert "评分要点" in ctx
    assert "质量保证" in ctx or "6" in ctx


def test_parse_markdown_llm_score_extract(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.domains.jobs.models import Job
    from app.domains.jobs.repository import JobRepository
    from app.domains.parse.handlers import handle_parse_markdown
    from app.integrations.llm import openai_compat
    from app.integrations.llm.base import LlmResult, LlmUsage

    def fake_chat(**_kwargs: object) -> LlmResult:
        return LlmResult(
            content=json.dumps(
                {
                    "scores": [
                        {
                            "name": "质量保证措施",
                            "points": 6,
                            "detail": "方案完整得 6 分",
                            "confidence": 0.9,
                        }
                    ],
                    "veto": [{"name": "弄虚作假", "detail": "取消投标资格", "confidence": 0.8}],
                },
                ensure_ascii=False,
            ),
            usage=LlmUsage(prompt_tokens=5, completion_tokens=10, total_tokens=15),
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)

    password = "Passw0rd1"
    username = "worker_extract"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(client, username, password)}"}

    # 配置可用默认模型，否则 enrich 会跳过
    admin_name = "admin_extract"
    session = factory()
    try:
        create_user(session, admin_name, UserRole.ADMIN.value, password=password)
    finally:
        session.close()
    admin_headers = {"Authorization": f"Bearer {login_token(client, admin_name, password)}"}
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

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "LLM 评分抽取", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    md_body = "# 招标\n\n## 评分办法\n质量保证措施（6分）\n"
    upload = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=headers,
        data={"kind": "md"},
        files={"file": ("tender.md", md_body.encode("utf-8"), "text/markdown")},
    )
    source_id = upload.json()["data"]["id"]
    started = client.post(
        f"/api/v1/projects/{project_id}/parse",
        headers=headers,
        json={"mode": "markdown", "source_file_id": source_id},
    )
    job_id = started.json()["data"]["job_id"]

    db: Session = factory()
    try:
        job = db.get(Job, job_id)
        assert job is not None
        result = handle_parse_markdown(db, job, ExecutionClaim.from_job(job))
        JobRepository(db).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    finally:
        db.close()

    pr = client.get(f"/api/v1/projects/{project_id}/parse-result", headers=headers)
    assert pr.status_code == 200
    scores = pr.json()["data"]["scores"]
    assert isinstance(scores, list) and scores
    assert any("质量保证" in str(s.get("name", "")) for s in scores)
    # 规则先从正文识别到部分评分项，LLM 再补全，保留组合来源状态。
    assert pr.json()["data"]["quality"].get("score_extract") == "llm+table_partial"


def test_confirm_empty_scores_requires_ack(client: TestClient) -> None:
    password = "Passw0rd1"
    username = "worker_gate"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(client, username, password)}"}

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "空评分门禁", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "养护", "summary": "概况"},
            "scores": [],
            "expected_revision": 1,
        },
    )

    blocked = client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={},
    )
    assert blocked.status_code == 400
    assert blocked.json()["code"] == 40041

    ok = client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    assert ok.status_code == 200
    proj = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert proj.json()["data"]["current_step"] == "plan"
