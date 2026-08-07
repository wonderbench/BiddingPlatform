"""同 payload 未结束 Job 复用。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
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


def test_create_job_reuses_identical_active(db_session: Session) -> None:
    svc = JobService(db_session)
    first = svc.create_job(
        JobCreateInput(type="write_chapters", project_id="p1", user_id="u1", payload={})
    )
    second = svc.create_job(
        JobCreateInput(type="write_chapters", project_id="p1", user_id="u1", payload={})
    )
    assert first.id == second.id
    assert first.status == JobStatus.PENDING.value

    different = svc.create_job(
        JobCreateInput(
            type="write_chapters",
            project_id="p1",
            user_id="u1",
            payload={"node_ids": ["n1"]},
        )
    )
    assert different.id != first.id
