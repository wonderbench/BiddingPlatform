"""ExecutionClaim / 目录写锁 / formal 取消线性化最小回归。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, assert_can_publish
from app.domains.jobs.models import Job
from app.domains.jobs.progress import merge_job_snapshot
from app.domains.jobs.repository import JobRepository
from app.domains.outline.errors import OutlineBusyError
from app.domains.outline.models import ProjectOutlineWriteLock
from app.domains.outline.write_lock import (
    acquire_outline_write_lock,
    release_outline_write_lock,
)
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user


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


def _seed(session: Session) -> tuple[str, str]:
    user = create_user(session, "claim_worker", UserRole.WORKER.value, password="Passw0rd1")
    project = Project(
        id=str(uuid4()),
        title="claim-lock",
        user_id=user.id,
        current_step=ProjectStep.OUTLINE.value,
    )
    session.add(project)
    session.commit()
    return user.id, project.id


def test_stale_claim_cannot_publish(client: TestClient) -> None:
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            cancel_requested=False,
            claim_generation=2,
            lease_owner="worker-a",
        )
        session.add(job)
        session.commit()
        with pytest.raises(LeaseLostError):
            assert_can_publish(session, job, claim_generation=1)


def test_outline_write_lock_conflict(client: TestClient) -> None:
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        _, project_id = _seed(session)
        acquire_outline_write_lock(session, project_id, "job-1")
        session.commit()
        with pytest.raises(OutlineBusyError):
            acquire_outline_write_lock(session, project_id, "job-2")
        release_outline_write_lock(session, project_id=project_id, job_id="job-1")
        session.commit()
        acquire_outline_write_lock(session, project_id, "job-2")
        session.commit()
        row = session.get(ProjectOutlineWriteLock, project_id)
        assert row is not None
        assert row.job_id == "job-2"


def test_mark_succeeded_allows_cancel_after_formal(client: TestClient) -> None:
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            cancel_requested=True,
            claim_generation=1,
            lease_owner="worker-a",
        )
        session.add(job)
        session.commit()
        repo = JobRepository(session)
        ok = repo.mark_succeeded(
            job,
            '{"formal_published": true}',
            claim_generation=1,
            allow_cancel_requested=True,
        )
        assert ok is True
        session.refresh(job)
        assert job.status == JobStatus.SUCCEEDED.value


def test_merge_job_snapshot_preserves_drafts(client: TestClient) -> None:
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            cancel_requested=False,
            claim_generation=1,
            lease_owner="worker-a",
            result_json='{"run_id":"r1","snapshot_seq":3,"draft_directions":[{"id":"d1"}]}',
        )
        session.add(job)
        session.commit()
        claim = ExecutionClaim.from_job(job)
        merge_job_snapshot(session, job, claim, stream="delta", chars=10)
        session.refresh(job)
        import json

        data = json.loads(job.result_json or "{}")
        assert data.get("snapshot_seq") == 4
        assert data.get("draft_directions")
        assert data.get("stream") == "delta"
        assert data.get("run_id") == "r1"
