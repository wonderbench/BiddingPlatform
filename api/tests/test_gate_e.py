"""Gate E：账号恢复、Job 运维、finding 整改、工作摘要。"""

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.audit.enums import AuditFindingSeverity, AuditFindingStatus
from app.domains.audit.models import AuditFinding, AuditProject
from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.models import Job
from app.domains.projects.models import Project
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _auth(client: TestClient, username: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_token(client, username)}"}


def test_last_admin_protection(client: TestClient, db_session: Session) -> None:
    admin = create_user(db_session, "only_admin", UserRole.ADMIN.value)
    headers = _auth(client, admin.username)
    resp = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        headers=headers,
        json={"role": "worker"},
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == 40312


def test_reset_password_revokes_old_token(client: TestClient, db_session: Session) -> None:
    admin = create_user(db_session, "admin_e", UserRole.ADMIN.value)
    worker = create_user(db_session, "worker_e", UserRole.WORKER.value)
    old = login_token(client, worker.username)
    admin_h = _auth(client, admin.username)
    reset = client.post(
        f"/api/v1/admin/users/{worker.id}/reset-password",
        headers=admin_h,
        json={"password": "newpass1"},
    )
    assert reset.status_code == 200
    assert reset.json()["data"]["must_change_password"] is True
    denied = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old}"})
    assert denied.status_code == 401


def test_admin_job_cancel_and_retry(client: TestClient, db_session: Session) -> None:
    admin = create_user(db_session, "admin_jobs", UserRole.ADMIN.value)
    worker = create_user(db_session, "worker_jobs", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=worker.id,
        title="job-proj",
        biz_type="其他",
        current_step="draft",
    )
    job = Job(
        id=str(uuid4()),
        type=JobType.WRITE_CHAPTERS.value if hasattr(JobType, "WRITE_CHAPTERS") else "write_chapters",
        project_id=project.id,
        user_id=worker.id,
        payload_json="{}",
        status=JobStatus.PENDING.value,
        attempts=0,
    )
    db_session.add_all([project, job])
    db_session.commit()

    headers = _auth(client, admin.username)
    listed = client.get("/api/v1/admin/jobs", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["data"]["total"] >= 1

    cancelled = client.post(f"/api/v1/admin/jobs/{job.id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["data"]["status"] == "cancelled"

    retried = client.post(f"/api/v1/admin/jobs/{job.id}/retry", headers=headers)
    assert retried.status_code == 200
    assert retried.json()["data"]["status"] == "pending"


def test_work_summary_and_finding_update(client: TestClient, db_session: Session) -> None:
    worker = create_user(db_session, "worker_sum", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=worker.id,
        title="sum-proj",
        biz_type="其他",
        current_step="write",
    )
    audit = AuditProject(
        id=str(uuid4()),
        user_id=worker.id,
        name="audit-sum",
        status="done",
        step=3,
        risk_count=1,
    )
    finding = AuditFinding(
        id=str(uuid4()),
        project_id=audit.id,
        severity=AuditFindingSeverity.HIGH.value,
        category="content",
        title="缺项",
        detail="详情",
        suggestion="补齐",
        status=AuditFindingStatus.OPEN.value,
    )
    db_session.add_all([project, audit, finding])
    db_session.commit()

    headers = _auth(client, worker.username)
    summary = client.get("/api/v1/auth/me/work-summary", headers=headers)
    assert summary.status_code == 200
    body = summary.json()["data"]
    assert any(p["id"] == project.id for p in body["recent_projects"])

    patched = client.patch(
        f"/api/v1/audit/projects/{audit.id}/findings/{finding.id}",
        headers=headers,
        json={"status": "resolved", "review_note": "已改"},
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["status"] == "resolved"
    assert patched.json()["data"]["review_note"] == "已改"
