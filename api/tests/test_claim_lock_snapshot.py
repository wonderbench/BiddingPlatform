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


def test_stale_claim_cannot_publish_direction_one(client: TestClient) -> None:
    """旧 claim 在写正式方向前被 require_publish 拒绝。"""
    from app.domains.jobs.fencing import require_publish
    from app.domains.outline.models import OutlineDirection

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        direction = OutlineDirection(
            id=str(uuid4()),
            project_id=project_id,
            sort=0,
            title="第一章",
            content_md="旧正式稿",
            chapter_key=str(uuid4()),
        )
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_DIRECTION_ONE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json=f'{{"direction_id":"{direction.id}"}}',
            status=JobStatus.RUNNING.value,
            attempts=1,
            cancel_requested=False,
            claim_generation=2,
            lease_owner="worker-b",
        )
        session.add(direction)
        session.add(job)
        session.commit()
        stale = ExecutionClaim(
            job_id=job.id, claim_generation=1, lease_owner="worker-a"
        )
        with pytest.raises(LeaseLostError):
            require_publish(session, job, stale)
        session.refresh(direction)
        assert direction.content_md == "旧正式稿"


def test_pipeline_tree_committed_skips_regen(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """publish_phase=tree_committed 时跳过方向/树 LLM，仅可读 resume 标记。"""
    from app.domains.outline import handlers as outline_handlers

    called: dict[str, int] = {"dirs": 0, "tree": 0, "alloc": 0}

    def _boom_dirs(*_a, **_k):
        called["dirs"] += 1
        raise AssertionError("directions LLM should be skipped")

    def _boom_tree(*_a, **_k):
        called["tree"] += 1
        raise AssertionError("tree LLM should be skipped")

    def _fake_alloc(*_a, **_k):
        called["alloc"] += 1
        return {"allocated": True}

    monkeypatch.setattr(outline_handlers.pipeline, "handle_gen_outline_directions", _boom_dirs)
    monkeypatch.setattr(outline_handlers.pipeline, "handle_gen_outline", _boom_tree)
    monkeypatch.setattr(outline_handlers.pipeline, "handle_alloc_word_length", _fake_alloc)

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json='{"include_alloc": true}',
            status=JobStatus.RUNNING.value,
            attempts=1,
            cancel_requested=False,
            claim_generation=1,
            lease_owner="worker-a",
            result_json='{"publish_phase":"tree_committed","run_id":"r1","snapshot_seq":2}',
        )
        session.add(job)
        session.commit()
        claim = ExecutionClaim.from_job(job)
        result = outline_handlers.handle_gen_outline_pipeline(session, job, claim)
        assert result.get("resumed_from") == "tree_committed"
        assert result.get("formal_published") is True
        assert result.get("alloc", {}).get("allocated") is True
        assert called == {"dirs": 0, "tree": 0, "alloc": 1}


def test_update_direction_blocked_by_write_lock(client: TestClient) -> None:
    from app.domains.outline.models import OutlineDirection
    from app.domains.outline.service import OutlineService
    from app.domains.auth.models import User

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        user = session.get(User, user_id)
        assert user is not None
        direction = OutlineDirection(
            id=str(uuid4()),
            project_id=project_id,
            sort=0,
            title="第一章",
            content_md="正文",
            chapter_key=str(uuid4()),
        )
        session.add(direction)
        acquire_outline_write_lock(session, project_id, "job-busy")
        session.commit()
        from app.domains.outline.schemas import OutlineDirectionUpdateRequest

        with pytest.raises(OutlineBusyError):
            OutlineService(session).update_direction(
                user,
                project_id,
                direction.id,
                OutlineDirectionUpdateRequest(content_md="篡改"),
            )


def test_admin_retry_reacquires_lock_and_conflict(client: TestClient) -> None:
    from app.domains.admin.service import AdminService
    from app.domains.admin.errors import AdminJobActionError
    from app.domains.auth.models import User
    from app.domains.outline.write_lock import reacquire_outline_write_lock

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        admin = create_user(session, "claim_admin", UserRole.ADMIN.value, password="Passw0rd1")
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.FAILED.value,
            attempts=1,
            cancel_requested=False,
            claim_generation=1,
            result_json='{"publish_phase":"tree_committed","run_id":"keep-me"}',
        )
        session.add(job)
        session.commit()

        # 无锁时可重取
        reacquire_outline_write_lock(session, project_id, job.id)
        session.commit()
        row = session.get(ProjectOutlineWriteLock, project_id)
        assert row is not None and row.job_id == job.id

        # 同 job 重入 OK
        reacquire_outline_write_lock(session, project_id, job.id)

        # 他 job 持锁 → admin retry 拒绝
        release_outline_write_lock(session, project_id=project_id, job_id=job.id)
        acquire_outline_write_lock(session, project_id, "other-job")
        session.commit()
        with pytest.raises(AdminJobActionError):
            AdminService(session).retry_job(admin, job.id)

        # 释放后可重试，且保留 result_json
        release_outline_write_lock(session, project_id=project_id, job_id="other-job")
        session.commit()
        item = AdminService(session).retry_job(admin, job.id)
        assert item.status == JobStatus.PENDING.value
        session.refresh(job)
        assert "tree_committed" in (job.result_json or "")
        lock = session.get(ProjectOutlineWriteLock, project_id)
        assert lock is not None and lock.job_id == job.id


def test_merge_terminal_result_preserves_phase() -> None:
    from app.domains.jobs.progress import merge_terminal_result

    job = Job(
        id="j1",
        type=JobType.GEN_OUTLINE_PIPELINE.value,
        payload_json="{}",
        status=JobStatus.RUNNING.value,
        result_json='{"run_id":"r1","snapshot_seq":5,"publish_phase":"tree_committed","draft_nodes":[1]}',
    )
    merged = merge_terminal_result(job, {"outcome": "succeeded", "pipeline": True})
    assert merged["run_id"] == "r1"
    assert merged["snapshot_seq"] == 5
    assert merged["publish_phase"] == "tree_committed"
    assert merged["draft_nodes"] == [1]
    assert merged["outcome"] == "succeeded"
    assert merged.get("partial") is False


def test_human_write_lock_blocks_job_and_releases(client: TestClient) -> None:
    from app.domains.outline.write_lock import (
        acquire_human_outline_write_lock,
        human_outline_write,
        reconcile_stale_outline_write_locks,
        release_outline_write_lock,
    )

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        with human_outline_write(session, project_id, user_id):
            with pytest.raises(OutlineBusyError):
                acquire_outline_write_lock(session, project_id, "job-other")
        # 退出上下文后锁已提交释放
        assert session.get(ProjectOutlineWriteLock, project_id) is None
        acquire_outline_write_lock(session, project_id, "job-ok")
        session.commit()
        release_outline_write_lock(session, job_id="job-ok")
        session.commit()

        # 残留 human 锁可被对账清理
        holder = acquire_human_outline_write_lock(session, project_id, user_id)
        session.commit()
        assert session.get(ProjectOutlineWriteLock, project_id) is not None
        n = reconcile_stale_outline_write_locks(session)
        assert n >= 1
        assert session.get(ProjectOutlineWriteLock, project_id) is None
        assert holder.startswith("human:")


def test_release_with_wrong_holder_does_not_delete_current_lock(client: TestClient) -> None:
    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        _, project_id = _seed(session)
        acquire_outline_write_lock(session, project_id, "job-new")
        session.commit()
        release_outline_write_lock(session, project_id=project_id, job_id="job-old")
        session.commit()
        row = session.get(ProjectOutlineWriteLock, project_id)
        assert row is not None
        assert row.job_id == "job-new"
        release_outline_write_lock(session, job_id="job-new")
        session.commit()


def test_human_lock_released_across_sessions(client: TestClient) -> None:
    """模拟请求 Session：业务 commit 后 finally 删锁必须持久化。"""
    from app.domains.auth.models import User
    from app.domains.outline.models import OutlineDirection
    from app.domains.outline.schemas import OutlineDirectionUpdateRequest
    from app.domains.outline.service import OutlineService

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    user_id, project_id = None, None
    direction_id = str(uuid4())
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        session.add(
            OutlineDirection(
                id=direction_id,
                project_id=project_id,
                sort=0,
                title="第一章",
                content_md="旧",
                chapter_key=str(uuid4()),
            )
        )
        session.commit()
        user = session.get(User, user_id)
        assert user is not None
        OutlineService(session).update_direction(
            user,
            project_id,
            direction_id,
            OutlineDirectionUpdateRequest(content_md="新"),
        )
    with SessionLocal() as session:
        assert session.get(ProjectOutlineWriteLock, project_id) is None
        user = session.get(User, user_id)
        assert user is not None
        OutlineService(session).update_direction(
            user,
            project_id,
            direction_id,
            OutlineDirectionUpdateRequest(content_md="再改"),
        )
        assert session.get(ProjectOutlineWriteLock, project_id) is None


def test_cas_claim_rejects_cancel_before_commit(client: TestClient) -> None:
    from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, cas_claim_for_publish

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
        claim = ExecutionClaim.from_job(job)
        job.cancel_requested = True
        session.flush()
        with pytest.raises(LeaseLostError):
            cas_claim_for_publish(session, claim)


def test_cas_claim_rejects_expired_lease(client: TestClient) -> None:
    from datetime import datetime, timedelta, timezone

    from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, cas_claim_for_publish

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=30)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            cancel_requested=False,
            claim_generation=3,
            lease_owner="worker-old",
            lease_until=past,
        )
        session.add(job)
        session.commit()
        with pytest.raises(LeaseLostError):
            cas_claim_for_publish(session, ExecutionClaim.from_job(job), lease_seconds=60)


def test_cas_claim_renews_unexpired_lease(client: TestClient) -> None:
    from datetime import datetime, timedelta, timezone

    from app.domains.jobs.fencing import ExecutionClaim, cas_claim_for_publish

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        soon = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=20)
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
            lease_until=soon,
        )
        session.add(job)
        session.commit()
        cas_claim_for_publish(session, ExecutionClaim.from_job(job), lease_seconds=300)
        session.commit()
        session.refresh(job)
        assert job.lease_until is not None
        assert job.lease_until > soon


def test_reconcile_picks_unique_winner_for_project(client: TestClient) -> None:
    from app.domains.outline.write_lock import reconcile_stale_outline_write_locks

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        j1 = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.PENDING.value,
            attempts=0,
        )
        j2 = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_DIRECTIONS.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.PENDING.value,
            attempts=0,
        )
        session.add_all([j1, j2])
        session.commit()
        n = reconcile_stale_outline_write_locks(session)
        assert n >= 1
        session.refresh(j1)
        session.refresh(j2)
        statuses = {j1.status, j2.status}
        assert JobStatus.CANCELLED.value in statuses
        assert JobStatus.PENDING.value in statuses or JobStatus.RUNNING.value in statuses
        lock = session.get(ProjectOutlineWriteLock, project_id)
        assert lock is not None
        winner = j1 if j1.status != JobStatus.CANCELLED.value else j2
        assert lock.job_id == winner.id


def test_cancel_finalizer_releases_outline_write_lock(client: TestClient) -> None:
    from app.domains.jobs.cancel_finalize import finalize_cancelled_job

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    with SessionLocal() as session:
        user_id, project_id = _seed(session)
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE_PIPELINE.value,
            project_id=project_id,
            user_id=user_id,
            payload_json="{}",
            status=JobStatus.CANCELLED.value,
            attempts=1,
            cancel_requested=True,
            claim_generation=1,
        )
        session.add(job)
        acquire_outline_write_lock(session, project_id, job.id)
        session.commit()
        assert session.get(ProjectOutlineWriteLock, project_id) is not None
        finalize_cancelled_job(session, job)
        session.commit()
        assert session.get(ProjectOutlineWriteLock, project_id) is None


def test_tree_committed_phase_payload_shape() -> None:
    """正式发布标记字段必须可被 resume 识别（与流水线同事务写入契约）。"""
    from app.domains.jobs.progress import merge_terminal_result

    job = Job(
        id="j-phase",
        type=JobType.GEN_OUTLINE_PIPELINE.value,
        payload_json="{}",
        status=JobStatus.RUNNING.value,
        result_json='{"run_id":"r","snapshot_seq":1}',
    )
    merged = merge_terminal_result(
        job,
        {
            "formal_published": True,
            "publish_phase": "tree_committed",
            "pipeline": True,
            "partial": False,
        },
    )
    assert merged["publish_phase"] == "tree_committed"
    assert merged["formal_published"] is True
    assert merged["run_id"] == "r"
