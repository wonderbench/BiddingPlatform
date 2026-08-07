"""Job 租约续期与有限重试。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.models import Base

import app.domains.auth.models  # noqa: F401
import app.domains.jobs.models  # noqa: F401
import app.domains.projects.models  # noqa: F401


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    yield session
    session.close()


def _make_job(session: Session, *, attempts: int = 0, status: str = JobStatus.PENDING.value) -> Job:
    job = Job(
        id="job-test-1",
        type="parse_markdown",
        payload_json="{}",
        status=status,
        attempts=attempts,
    )
    session.add(job)
    session.commit()
    return job


def test_claim_next_expired_running_is_atomic(db_session: Session) -> None:
    """租约过期的 RUNNING 只能被一个认领者原子抢走。"""
    from datetime import datetime, timedelta, timezone

    job = _make_job(db_session, status=JobStatus.RUNNING.value)
    job.lease_owner = "worker-old"
    job.lease_until = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=30)
    job.attempts = 1
    db_session.commit()

    repo = JobRepository(db_session)
    first = repo.claim_next("worker-a", 60)
    assert first is not None
    assert first.lease_owner == "worker-a"
    assert first.attempts == 2

    # 模拟另一连接在 lease 仍有效时再次认领：应失败
    second = repo.claim_next("worker-b", 60)
    assert second is None
    db_session.refresh(job)
    assert job.lease_owner == "worker-a"
    assert job.attempts == 2


def test_renew_lease_only_for_matching_owner(db_session: Session) -> None:
    job = _make_job(db_session)
    repo = JobRepository(db_session)
    claimed = repo.claim_next("worker-a", 120)
    assert claimed is not None
    assert claimed.lease_owner == "worker-a"

    assert repo.renew_lease(job.id, "worker-a", 120) is True
    assert repo.renew_lease(job.id, "worker-b", 120) is False

    db_session.refresh(job)
    assert job.lease_until is not None
    assert job.lease_owner == "worker-a"


def test_mark_failed_or_retry_requeues_until_max(db_session: Session) -> None:
    job = _make_job(db_session)
    repo = JobRepository(db_session)
    claimed = repo.claim_next("worker-a", 60)
    assert claimed is not None
    assert claimed.attempts == 1

    repo.mark_failed_or_retry(claimed, "err-1", max_attempts=3)
    db_session.refresh(claimed)
    assert claimed.status == JobStatus.PENDING.value
    assert claimed.error == "err-1"
    assert claimed.lease_owner is None

    claimed2 = repo.claim_next("worker-a", 60)
    assert claimed2 is not None
    assert claimed2.attempts == 2
    repo.mark_failed_or_retry(claimed2, "err-2", max_attempts=3)
    db_session.refresh(claimed2)
    assert claimed2.status == JobStatus.PENDING.value

    claimed3 = repo.claim_next("worker-a", 60)
    assert claimed3 is not None
    assert claimed3.attempts == 3
    repo.mark_failed_or_retry(claimed3, "err-3", max_attempts=3)
    db_session.refresh(claimed3)
    assert claimed3.status == JobStatus.FAILED.value


def test_set_running_progress_keeps_running(db_session: Session) -> None:
    job = _make_job(db_session)
    repo = JobRepository(db_session)
    claimed = repo.claim_next("worker-a", 60)
    assert claimed is not None
    repo.set_running_progress(claimed, '{"partial":true,"chars":12}')
    db_session.refresh(claimed)
    assert claimed.status == JobStatus.RUNNING.value
    assert claimed.result_json == '{"partial":true,"chars":12}'
