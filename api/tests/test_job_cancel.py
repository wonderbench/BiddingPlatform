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
