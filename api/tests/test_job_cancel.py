"""协作取消 Job：pending 立即失败；running 置 cancel_requested。"""

from __future__ import annotations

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
from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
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
    username = "worker_job_cancel"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def test_cancel_pending_job_marks_cancelled(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        from app.domains.auth.models import User

        user = session.query(User).filter(User.username == "worker_job_cancel").one()
        job = JobService(session).create_job(
            JobCreateInput(
                type="write_chapters",
                project_id=None,
                user_id=user.id,
                payload={"node_ids": ["n1"]},
            )
        )
        job_id = job.id
    finally:
        session.close()

    resp = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["status"] == JobStatus.CANCELLED.value
    assert data["error"] == "用户取消"

    session = factory()
    try:
        row = session.get(Job, job_id)
        assert row is not None
        assert row.cancel_requested is True
        assert row.status == JobStatus.CANCELLED.value
    finally:
        session.close()


def test_cancel_running_sets_flag_only(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        from app.domains.auth.models import User

        user = session.query(User).filter(User.username == "worker_job_cancel").one()
        job = JobService(session).create_job(
            JobCreateInput(
                type="write_chapters",
                project_id=None,
                user_id=user.id,
                payload={},
            )
        )
        job.status = JobStatus.RUNNING.value
        job.lease_owner = "w1"
        session.commit()
        job_id = job.id
    finally:
        session.close()

    resp = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["status"] == JobStatus.RUNNING.value

    session = factory()
    try:
        row = session.get(Job, job_id)
        assert row is not None
        assert row.cancel_requested is True
        assert row.status == JobStatus.RUNNING.value
    finally:
        session.close()


def test_mark_failed_or_retry_skips_retry_on_user_cancel() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        job = Job(
            id="job-cancel-retry",
            type="write_chapters",
            project_id=None,
            user_id=None,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="w1",
            cancel_requested=True,
        )
        session.add(job)
        session.commit()
        JobRepository(session).mark_failed_or_retry(job, "用户取消", max_attempts=5)
        session.refresh(job)
        assert job.status == JobStatus.CANCELLED.value
        assert job.error == "用户取消"
    finally:
        session.close()


def test_cancel_pending_gen_plan_clears_generating(client: TestClient) -> None:
    """pending 取消须清 plan.meta.generating（Worker 不会再跑 handler）。"""
    import json
    from uuid import uuid4

    from app.domains.auth.models import User
    from app.domains.plan.models import WritingPlan
    from app.domains.projects.models import Project

    headers = {"Authorization": f"Bearer {_token(client)}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        user = session.query(User).filter(User.username == "worker_job_cancel").one()
        project_id = str(uuid4())
        session.add(
            Project(
                id=project_id,
                user_id=user.id,
                title="cancel-plan",
                biz_type="道路工程",
                current_step="plan",
            )
        )
        session.add(
            WritingPlan(
                project_id=project_id,
                content_md="正式稿",
                meta_json=json.dumps(
                    {
                        "generating": True,
                        "draft_md": "草稿",
                        "prior_content_md": "恢复稿",
                    },
                    ensure_ascii=False,
                ),
            )
        )
        job = JobService(session).create_job(
            JobCreateInput(
                type="gen_plan",
                project_id=project_id,
                user_id=user.id,
                payload={},
            )
        )
        job_id = job.id
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == JobStatus.CANCELLED.value

    session = factory()
    try:
        plan = session.get(WritingPlan, project_id)
        assert plan is not None
        assert plan.content_md == "恢复稿"
        meta = json.loads(plan.meta_json or "{}")
        assert meta.get("generating") is False
        assert meta.get("failed") is True
        assert "prior_content_md" not in meta
        # 已流出的部分草稿保留为未发布草稿，并签发草稿版本供手工接续
        assert meta.get("draft_md") == "草稿"
        assert meta.get("unpublished_draft") is True
        assert meta.get("draft_revision") == 1
    finally:
        session.close()


def test_cancel_pending_export_marks_export_failed(client: TestClient) -> None:
    import json
    from uuid import uuid4

    from app.domains.auth.models import User
    from app.domains.export.enums import ExportStatus
    from app.domains.export.models import Export
    from app.domains.projects.models import Project

    headers = {"Authorization": f"Bearer {_token(client)}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        user = session.query(User).filter(User.username == "worker_job_cancel").one()
        project_id = str(uuid4())
        export_id = str(uuid4())
        session.add(
            Project(
                id=project_id,
                user_id=user.id,
                title="cancel-export",
                biz_type="道路工程",
                current_step="export",
            )
        )
        session.add(
            Export(
                id=export_id,
                project_id=project_id,
                status=ExportStatus.PENDING.value,
            )
        )
        job = JobService(session).create_job(
            JobCreateInput(
                type="export_docx",
                project_id=project_id,
                user_id=user.id,
                payload={"export_id": export_id},
            )
        )
        job_id = job.id
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
    assert resp.status_code == 200

    session = factory()
    try:
        row = session.get(Export, export_id)
        assert row is not None
        assert row.status == ExportStatus.FAILED.value
        assert row.error == "用户取消"
    finally:
        session.close()
