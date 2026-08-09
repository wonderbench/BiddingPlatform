"""Gate C：存储完整性扫描 + MD→DOCX 最短链路（假 LLM）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import io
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
from app.domains.admin.integrity import scan_storage_integrity
from app.domains.auth.enums import UserRole
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.export.handlers import handle_export_docx
from app.domains.jobs.models import Job
from app.domains.outline.models import OutlineNode
from app.domains.plan.models import WritingPlan
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.domains.sources.models import SourceFile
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
        test_client.files_root = files_root  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _token(client: TestClient, username: str = "worker_gate_c") -> str:
    password = "Passw0rd1"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def test_storage_integrity_reports_missing_source(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    files_root: Path = client.files_root  # type: ignore[attr-defined]
    session = factory()
    try:
        from app.domains.auth.models import User

        admin = create_user(session, "admin_gate_c", UserRole.ADMIN.value, password="Passw0rd1")
        pid = str(uuid4())
        session.add(
            Project(
                id=pid,
                user_id=admin.id,
                title="完整性",
                biz_type="其他",
                current_step=ProjectStep.EXTRACT.value,
            )
        )
        session.add(
            SourceFile(
                id=str(uuid4()),
                project_id=pid,
                kind="md",
                path="projects/x/missing.md",
                original_name="missing.md",
                size=1,
                sha256="a" * 64,
            )
        )
        session.commit()
        report = scan_storage_integrity(session, files_root=files_root)
        assert report.checked >= 1
        assert any(m.kind == "source" for m in report.missing)
    finally:
        session.close()

    token = login_token(client, "admin_gate_c", "Passw0rd1")
    resp = client.get(
        "/api/v1/admin/storage-integrity",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["missing_count"] >= 1


def test_md_to_docx_smoke_chain(client: TestClient) -> None:
    """最短闭环：建项目 → 上传 MD → 规划/目录/正文 → 导出 DOCX。"""
    token = _token(client)
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "GateC MD 闭环", "biz_type": "道路工程"},
    )
    assert created.status_code == 200
    project_id = created.json()["data"]["id"]

    md_bytes = "# 招文\n\n技术评分：质量保障 10 分。\n".encode("utf-8")
    up = client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=headers,
        data={"kind": "md"},
        files={"file": ("tender.md", io.BytesIO(md_bytes), "text/markdown")},
    )
    assert up.status_code == 200, up.text

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        project = session.get(Project, project_id)
        assert project is not None
        project.current_step = ProjectStep.WRITE.value
        session.add(
            WritingPlan(
                project_id=project_id,
                content_md="## 规划\n\n质量与进度保障。",
                confirmed=True,
                revision=1,
            )
        )
        n1, n2 = str(uuid4()), str(uuid4())
        session.add_all(
            [
                OutlineNode(
                    id=n1,
                    project_id=project_id,
                    parent_id=None,
                    title="第一章",
                    level=1,
                    target_words=100,
                    sort=0,
                ),
                OutlineNode(
                    id=n2,
                    project_id=project_id,
                    parent_id=n1,
                    title="质量保障",
                    level=2,
                    target_words=80,
                    sort=1,
                ),
            ]
        )
        session.add(
            Chapter(
                id=str(uuid4()),
                project_id=project_id,
                outline_node_id=n2,
                content_md="## 质量保障\n\n落实专人专岗。",
                status=ChapterStatus.DRAFT.value,
                version=1,
            )
        )
        session.commit()
    finally:
        session.close()

    started = client.post(f"/api/v1/projects/{project_id}/export", headers=headers)
    assert started.status_code == 200, started.text
    export_id = started.json()["data"]["export_id"]
    job_id = started.json()["data"]["job_id"]

    session = factory()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_export_docx(session, job, ExecutionClaim.from_job(job))
        assert result.get("path")
        out = Path(result["path"])
        assert out.is_file()
        assert out.stat().st_size > 1000
    finally:
        session.close()

    status = client.get(f"/api/v1/exports/{export_id}", headers=headers)
    assert status.status_code == 200
    assert status.json()["data"]["status"] == "succeeded"

    listed = client.get(f"/api/v1/projects/{project_id}/exports", headers=headers)
    assert listed.status_code == 200
    data = listed.json()["data"]
    assert isinstance(data, dict) and isinstance(data.get("items"), list)
    assert len(data["items"]) >= 1
