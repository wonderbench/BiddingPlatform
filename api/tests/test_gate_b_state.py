"""Gate B：章节乐观锁、租约 fencing、Job 幂等键。"""

from __future__ import annotations

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.jobs.fencing import LeaseLostError, assert_can_publish, clear_lease_lost, mark_lease_lost
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.models import Job
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.models import OutlineNode
from app.domains.projects.enums import ProjectStep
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


def _seed_write_chapter(db: Session, user_id: str) -> tuple[str, str]:
    pid = str(uuid4())
    nid = str(uuid4())
    cid = str(uuid4())
    db.add(
        Project(
            id=pid,
            user_id=user_id,
            title="t",
            biz_type="道路工程",
            current_step=ProjectStep.WRITE.value,
        )
    )
    db.flush()
    db.add(
        OutlineNode(
            id=nid,
            project_id=pid,
            parent_id=None,
            title="章",
            level=1,
            target_words=100,
            sort=0,
        )
    )
    db.flush()
    db.add(
        Chapter(
            id=cid,
            project_id=pid,
            outline_node_id=nid,
            content_md="v1",
            status=ChapterStatus.DRAFT.value,
            version=3,
        )
    )
    db.commit()
    return pid, cid


def test_chapter_patch_version_conflict(client: TestClient, db_session: Session) -> None:
    user = create_user(db_session, "ver_worker", UserRole.WORKER.value)
    token = login_token(client, user.username)
    pid, cid = _seed_write_chapter(db_session, user.id)
    bad = client.patch(
        f"/api/v1/projects/{pid}/chapters/{cid}",
        headers={"Authorization": f"Bearer {token}"},
        json={"content_md": "x", "expected_version": 1},
    )
    assert bad.status_code == 409
    assert bad.json()["code"] == 40964
    ok = client.patch(
        f"/api/v1/projects/{pid}/chapters/{cid}",
        headers={"Authorization": f"Bearer {token}"},
        json={"content_md": "v2", "expected_version": 3},
    )
    assert ok.status_code == 200
    assert ok.json()["data"]["version"] == 4
    assert ok.json()["data"]["content_md"] == "v2"


def test_job_idempotency_reuses(db_session: Session) -> None:
    uid = str(uuid4())
    from app.domains.auth.models import User

    db_session.add(
        User(id=uid, username=f"u_{uid[:8]}", password_hash="x", role="worker", nickname="t")
    )
    db_session.commit()
    svc = JobService(db_session)
    a = svc.create_job(
        JobCreateInput(
            type=JobType.GEN_PLAN.value,
            user_id=uid,
            project_id=None,
            payload={"x": 1},
            idempotency_key="idem-1",
        )
    )
    b = svc.create_job(
        JobCreateInput(
            type=JobType.GEN_PLAN.value,
            user_id=uid,
            project_id=None,
            payload={"x": 2},
            idempotency_key="idem-1",
        )
    )
    assert a.id == b.id


def test_jobs_metadata_has_idempotency_unique_index() -> None:
    """create_all 环境须具备与 m27 同名的唯一索引（防模型/迁移漂移）。"""
    from app.domains.jobs.models import Job

    names = {idx.name for idx in Job.__table__.indexes}
    assert "ux_jobs_user_idempotency" in names
    ux = next(i for i in Job.__table__.indexes if i.name == "ux_jobs_user_idempotency")
    assert ux.unique is True


def test_assert_can_publish_rejects_lost_lease(db_session: Session) -> None:
    job = Job(
        id=str(uuid4()),
        type=JobType.GEN_PLAN.value,
        status=JobStatus.RUNNING.value,
        payload_json="{}",
        attempts=1,
        claim_generation=2,
        lease_owner="w1",
    )
    db_session.add(job)
    db_session.commit()
    clear_lease_lost(job.id)
    assert_can_publish(db_session, job, claim_generation=2)
    mark_lease_lost(job.id)
    with pytest.raises(LeaseLostError):
        assert_can_publish(db_session, job, claim_generation=2)
    clear_lease_lost(job.id)
