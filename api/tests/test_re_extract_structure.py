"""仅重抽结构：复用 markdown_path，保留评分，回填 toc/boq。"""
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
from app.domains.auth.enums import UserRole
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.parse.handlers import handle_extract_structure, handle_parse_markdown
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


def _token(client: TestClient) -> str:
    password = "Passw0rd1"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "worker_reextract", UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, "worker_reextract", password)


def test_re_extract_structure_preserves_scores_and_fills_boq(client: TestClient) -> None:
    token = _token(client)
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "重抽样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]

    md_body = """# 第一章投标邀请函

**总目录**

- 第一章投标邀请函
- 第二章投标人须知

# 第二章投标人须知

**附件1：某某项目清单及单价最高限价**
<table><tr><td>序号</td><td>项目名称</td><td>工程量</td><td>最高限价单价</td></tr>
<tr><td>1</td><td>标志板维修</td><td>46</td><td>231.20</td></tr></table>
"""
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
        json={"mode": "markdown", "source_file_id": source_id, "quality_tier": "light"},
    )
    job_id = started.json()["data"]["job_id"]
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_parse_markdown(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
    finally:
        session.close()

    # 人工写入评分，验证重抽后仍保留
    patched = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "scores": [{"name": "实施方案", "points": 60, "detail": "人工评分", "source": "manual"}],
            "expected_revision": 1,
        },
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["scores"][0]["name"] == "实施方案"

    re = client.post(
        f"/api/v1/projects/{project_id}/parse-result/re-extract",
        headers=headers,
    )
    assert re.status_code == 200
    assert re.json()["data"]["job_type"] == "extract_structure"
    re_job_id = re.json()["data"]["job_id"]

    session = SessionLocal()
    try:
        job = session.get(Job, re_job_id)
        assert job is not None
        payload = json.loads(job.payload_json)
        assert payload["quality_tier"] == "light"
        assert payload["preserve_scores"] is True
        result = handle_extract_structure(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, json.dumps(result, ensure_ascii=False))
        assert result["section_count"] >= 2
        assert result["boq_chars"] > 0
    finally:
        session.close()

    pr = client.get(f"/api/v1/projects/{project_id}/parse-result", headers=headers)
    data = pr.json()["data"]
    assert data["scores"][0]["name"] == "实施方案"
    assert data["boq"] and "标志板维修" in data["boq"]
    toc = data["overview"]["toc"]
    assert any("第一章" in t for t in toc)
    assert data["quality"].get("score_extract") == "preserved"


def test_light_re_extract_preserves_llm_overview(client: TestClient) -> None:
    """light 重抽更新 toc/boq/标题，但保留已 LLM 整理的概况。"""
    token = _token(client)
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "概况保留", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    md_body = """# 第一章投标邀请函

项目名称：某某道路养护项目

**总目录**

- 第一章投标邀请函
- 第二章投标人须知

# 第二章投标人须知

<table><tr><td>序号</td><td>项目名称</td></tr><tr><td>1</td><td>养护</td></tr></table>
"""
    upload = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=headers,
        data={"kind": "md"},
        files={"file": ("t.md", md_body.encode("utf-8"), "text/markdown")},
    )
    source_id = upload.json()["data"]["id"]
    started = client.post(
        f"/api/v1/projects/{project_id}/parse",
        headers=headers,
        json={"mode": "markdown", "source_file_id": source_id, "quality_tier": "light"},
    )
    job_id = started.json()["data"]["job_id"]
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        handle_parse_markdown(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, "{}")
    finally:
        session.close()

    llm_summary = "# 工程概况\n\n## 一、项目概况\n\n" + ("整理后的概况正文。" * 8)
    patched = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {
                "title": "某某道路养护项目",
                "summary": llm_summary,
                "summary_source": "llm",
                "toc": ["第一章投标邀请函", "第二章投标人须知"],
                "sections": ["第一章投标邀请函", "第二章投标人须知"],
                "biz_type": "道路工程",
            },
            "expected_revision": 1,
        },
    )
    assert patched.status_code == 200

    re = client.post(
        f"/api/v1/projects/{project_id}/parse-result/re-extract",
        headers=headers,
        json={"quality_tier": "light"},
    )
    re_job_id = re.json()["data"]["job_id"]
    session = SessionLocal()
    try:
        job = session.get(Job, re_job_id)
        assert job is not None
        handle_extract_structure(session, job, ExecutionClaim.from_job(job))
        JobRepository(session).mark_succeeded(job, "{}")
    finally:
        session.close()

    pr = client.get(f"/api/v1/projects/{project_id}/parse-result", headers=headers)
    data = pr.json()["data"]
    assert data["overview"]["summary"] == llm_summary
    assert data["overview"]["summary_source"] == "llm"
    assert data["quality"].get("overview_extract") == "preserved_llm"
    assert data["overview"]["title"] == "某某道路养护项目"
    assert data["quality"].get("score_extract") == "preserved"
