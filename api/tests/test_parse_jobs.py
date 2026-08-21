"""M3：上传 MD → parse_markdown → parse_result。"""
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
from app.domains.parse.handlers import handle_parse_markdown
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
        # 挂到 client 上供测试取同一引擎会话
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _token(client: TestClient) -> str:
    password = "Passw0rd1"
    username = "worker_parse"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def test_upload_md_parse_markdown_creates_result(client: TestClient) -> None:
    token = _token(client)
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "MD 解析样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    assert created.status_code == 200
    project_id = created.json()["data"]["id"]

    md_body = """# 某道路养护招标

## 工程概况
本项目位于示范区，服务期一年。

## 评分办法
质量保证措施（6分）
"""
    upload = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=headers,
        data={"kind": "md"},
        files={"file": ("tender.md", md_body.encode("utf-8"), "text/markdown")},
    )
    assert upload.status_code == 200
    assert upload.json()["code"] == 0
    source_id = upload.json()["data"]["id"]
    assert upload.json()["data"]["kind"] == "md"

    listed = client.get(f"/api/v1/projects/{project_id}/sources", headers=headers)
    assert listed.status_code == 200
    sources = listed.json()["data"]
    assert isinstance(sources, list) and len(sources) >= 1
    assert sources[0]["id"] == source_id
    assert sources[0]["original_name"] == "tender.md"

    started = client.post(
        f"/api/v1/projects/{project_id}/parse",
        headers=headers,
        json={"mode": "markdown", "source_file_id": source_id},
    )
    assert started.status_code == 200
    job_id = started.json()["data"]["job_id"]
    assert started.json()["data"]["job_type"] == "parse_markdown"

    # 同步执行 worker handler（测试内不启循环）
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_parse_markdown(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    finally:
        session.close()

    job_resp = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert job_resp.status_code == 200
    job_data = job_resp.json()["data"]
    assert job_data["status"] == "succeeded"
    assert "markdown_path" not in (job_data["result"] or {})

    pr = client.get(f"/api/v1/projects/{project_id}/parse-result", headers=headers)
    assert pr.status_code == 200
    data = pr.json()["data"]
    assert data["project_id"] == project_id
    assert "markdown_path" not in data
    assert data["revision"] >= 1
    markdown = client.get(
        f"/api/v1/projects/{project_id}/parse-result/markdown?max_chars=12",
        headers=headers,
    )
    assert markdown.status_code == 200
    markdown_data = markdown.json()["data"]
    assert markdown_data["content_md"]
    assert markdown_data["total_chars"] >= len(markdown_data["content_md"])
    assert data["overview"]["title"]
    assert "工程概况" in data["overview"]["summary"] or data["overview"]["title"]

    # 非手工来源禁止用 markdown_text 覆盖完整招文
    blocked = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "补录标题", "summary": "手动补录概况"},
            "markdown_text": "# 补录\n",
            "expected_revision": data["revision"],
        },
    )
    assert blocked.status_code == 400
    assert blocked.json()["code"] == 40044

    patch = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "补录标题", "summary": "手动补录概况"},
            "expected_revision": data["revision"],
        },
    )
    assert patch.status_code == 200
    assert patch.json()["data"]["overview"]["title"] == "补录标题"

    confirm = client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    assert confirm.status_code == 200

    proj = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert proj.json()["data"]["current_step"] == "plan"
