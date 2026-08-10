"""正式发布事务：篇幅 draft→CAS、解析同事务凭据。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError
from app.domains.jobs.models import Job
from app.domains.outline.models import OutlineNode
from app.domains.outline.service import OutlineService
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.models import Base
from tests.auth_helpers import create_user


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Session, None, None]:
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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        get_settings.cache_clear()


def test_alloc_cas_fail_does_not_persist_target_words(db: Session) -> None:
    user = create_user(db, "alloc_w", UserRole.WORKER.value, password="Passw0rd1")
    pid = str(uuid4())
    db.add(
        Project(
            id=pid,
            title="alloc",
            user_id=user.id,
            current_step=ProjectStep.OUTLINE.value,
            biz_type="道路养护",
        )
    )
    leaf = OutlineNode(
        id=str(uuid4()),
        project_id=pid,
        parent_id=None,
        title="叶",
        level=1,
        target_words=0,
        sort=0,
        chapter_key=str(uuid4()),
        score_refs_json="[]",
        knowledge_mode="inherit",
    )
    job = Job(
        id=str(uuid4()),
        type=JobType.ALLOC_WORD_LENGTH.value,
        project_id=pid,
        user_id=user.id,
        payload_json="{}",
        status=JobStatus.RUNNING.value,
        attempts=1,
        claim_generation=1,
        lease_owner="w1",
        cancel_requested=True,  # CAS 必败
    )
    db.add_all([leaf, job])
    db.commit()

    with pytest.raises(LeaseLostError):
        OutlineService(db).apply_smart_word_length_and_advance(
            pid,
            user_id=user.id,
            job_id=job.id,
            claim=ExecutionClaim.from_job(job),
        )

    db.refresh(leaf)
    assert int(leaf.target_words or 0) == 0
