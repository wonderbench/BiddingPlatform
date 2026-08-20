"""目录 AI 扩展/优化/差异化（mock LLM）。"""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.outline.ai_edit import (
    handle_outline_ai_diff,
    handle_outline_ai_expand,
    handle_outline_ai_optimize,
)
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.main import app
from app.models import Base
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


def _worker_headers(client: TestClient, username: str = "ai_edit_worker") -> dict[str, str]:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password="Passw0rd1")
    finally:
        session.close()
    token = login_token(client, username, "Passw0rd1")
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(client: TestClient) -> dict[str, str]:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "ai_edit_admin", UserRole.ADMIN.value, password="Passw0rd1")
    finally:
        session.close()
    token = login_token(client, "ai_edit_admin", "Passw0rd1")
    return {"Authorization": f"Bearer {token}"}


def _seed_outline_project(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "AI 编辑样例", "biz_type": "道路工程"},
    )
    project_id = created.json()["data"]["id"]
    root_id = str(uuid4())
    child_id = str(uuid4())
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {
                    "id": root_id,
                    "parent_id": None,
                    "title": "第一章 概述",
                    "level": 1,
                    "sort": 0,
                    "target_words": 0,
                },
                {
                    "id": child_id,
                    "parent_id": root_id,
                    "title": "第一节 背景",
                    "level": 2,
                    "sort": 0,
                    "target_words": 0,
                },
            ],
            "expected_revision": 1,
        },
    )
    return project_id, root_id


def _ensure_llm_defaults(client: TestClient, headers: dict[str, str]) -> None:
    admin = _admin_headers(client)
    provider = client.post(
        "/api/v1/settings/providers",
        headers=admin,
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
        headers=admin,
        json={"model_id": "deepseek-v4-flash", "display_name": "Flash"},
    )
    mid = model.json()["data"]["id"]
    client.put(
        "/api/v1/settings/defaults",
        headers=headers,
        json={"plan_model": f"{pid}:{mid}", "write_model": f"{pid}:{mid}"},
    )


def _run_and_succeed(session: Session, job_id: str, handler) -> dict:
    from app.domains.jobs.fencing import ExecutionClaim

    job = session.get(Job, job_id)
    assert job is not None
    result = handler(session, job, ExecutionClaim.from_job(job))
    JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    return result


def test_outline_ai_expand_optimize_diff(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_chat_stream(**kwargs: object) -> LlmResult:
        body = json.dumps(
            [
                {
                    "title": "AI 新增节",
                    "children": [{"title": "AI 子点", "children": []}],
                }
            ],
            ensure_ascii=False,
        )
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta(body)
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=5, completion_tokens=8, total_tokens=13),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_chat_stream)

    headers = _worker_headers(client)
    project_id, root_id = _seed_outline_project(client, headers)
    _ensure_llm_defaults(client, headers)
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]

    expand = client.post(
        f"/api/v1/projects/{project_id}/outline/ai/expand",
        headers=headers,
        json={
            "mode": "add_child",
            "node_id": root_id,
            "user_require": "补充质量保障",
            "count": 1,
            "max_depth": 2,
        },
    )
    assert expand.status_code == 200
    expand_job = expand.json()["data"]["job_id"]
    session = SessionLocal()
    try:
        result = _run_and_succeed(session, expand_job, handle_outline_ai_expand)
        assert result["action"] == "add_child"
        assert result["nodes"]
        assert result["nodes"][0]["title"] == "AI 新增节"
    finally:
        session.close()

    optimize = client.post(
        f"/api/v1/projects/{project_id}/outline/ai/optimize",
        headers=headers,
        json={"node_id": root_id, "user_require": "标题更专业"},
    )
    assert optimize.status_code == 200
    opt_job = optimize.json()["data"]["job_id"]
    session = SessionLocal()
    try:
        result = _run_and_succeed(session, opt_job, handle_outline_ai_optimize)
        assert result["action"] == "optimize"
        assert result["nodes"]
    finally:
        session.close()

    diff = client.post(
        f"/api/v1/projects/{project_id}/outline/ai/diff",
        headers=headers,
        json={"node_id": root_id, "user_require": "贴合道路养护"},
    )
    assert diff.status_code == 200
    diff_job = diff.json()["data"]["job_id"]
    session = SessionLocal()
    try:
        result = _run_and_succeed(session, diff_job, handle_outline_ai_diff)
        assert result["action"] == "diff"
        assert result["node_id"] == root_id
        assert result["nodes"]
    finally:
        session.close()

    one_click = client.post(
        f"/api/v1/projects/{project_id}/outline/ai/diff",
        headers=headers,
        json={"node_id": None, "user_require": ""},
    )
    assert one_click.status_code == 200
    all_job = one_click.json()["data"]["job_id"]
    session = SessionLocal()
    try:
        result = _run_and_succeed(session, all_job, handle_outline_ai_diff)
        assert result["action"] == "diff"
        assert result["node_id"] is None
        assert result["nodes"]
    finally:
        session.close()


def test_outline_ai_expand_viewer_forbidden(client: TestClient) -> None:
    worker = _worker_headers(client, "ai_owner")
    project_id, root_id = _seed_outline_project(client, worker)

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "ai_viewer", UserRole.VIEWER.value, password="Passw0rd1")
    finally:
        session.close()
    viewer = {"Authorization": f"Bearer {login_token(client, 'ai_viewer', 'Passw0rd1')}"}

    resp = client.post(
        f"/api/v1/projects/{project_id}/outline/ai/expand",
        headers=viewer,
        json={"mode": "add_sibling", "node_id": root_id},
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == 40313
