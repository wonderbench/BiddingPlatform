"""Worker 异常路径 rollback-first：脏 Session 不得随终态 commit 落库。"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import worker as worker_mod
from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job
from app.domains.parse.handlers import ParseJobError
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.models import Base

import app.domains.auth.models  # noqa: F401
import app.domains.jobs.models  # noqa: F401
import app.domains.projects.models  # noqa: F401


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    yield session
    session.close()


@pytest.mark.parametrize(
    ("exc_kind", "expected_error"),
    [
        ("runtime", "RuntimeError"),  # 未捕获崩溃 → 内部错误
        ("domain", "解析失败"),  # 领域 JobError → 原样落错
    ],
)
def test_process_one_rolls_back_dirty_session_before_terminal(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    exc_kind: str,
    expected_error: str,
) -> None:
    """Handler 抛错留下未提交脏写入时：终态落库不得连带提交脏数据。"""
    project = Project(
        id=str(uuid4()),
        title="原标题",
        user_id="u1",
        current_step=ProjectStep.DRAFT.value,
    )
    job = Job(
        id=str(uuid4()),
        type="parse_markdown",
        project_id=project.id,
        user_id="u1",
        payload_json="{}",
        status=JobStatus.PENDING.value,
        attempts=0,
    )
    db_session.add_all([project, job])
    db_session.commit()

    def _dirty_handler(db: Session, j: Job, _claim: object) -> dict:
        proj = db.get(Project, j.project_id)
        assert proj is not None
        # 模拟 Handler 崩溃前的未提交脏写入：改既有行 + 遗留新建对象
        proj.title = "脏标题"
        db.add(
            Job(
                id=str(uuid4()),
                type="parse_markdown",
                payload_json="{}",
                status=JobStatus.PENDING.value,
                attempts=0,
            )
        )
        if exc_kind == "domain":
            raise ParseJobError("解析失败")
        raise RuntimeError("boom")

    @contextmanager
    def _noop_lease(_job_id: str, _worker_id: str, _lease_seconds: int) -> Iterator[None]:
        yield

    monkeypatch.setitem(worker_mod.HANDLERS, "parse_markdown", _dirty_handler)
    monkeypatch.setattr(worker_mod, "_lease_renewal", _noop_lease)

    done = worker_mod.process_one(db_session, "worker-t")
    assert done is True

    db_session.refresh(job)
    assert job.status in (JobStatus.PENDING.value, JobStatus.FAILED.value)
    assert expected_error in (job.error or "")
    # 关键断言：脏写入未随终态 commit 落库
    db_session.refresh(project)
    assert project.title == "原标题"
    stray = db_session.query(Job).filter(Job.id != job.id).count()
    assert stray == 0
