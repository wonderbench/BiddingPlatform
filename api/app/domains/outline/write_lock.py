"""项目级目录写锁：同项目同时仅允许一个改方向/树/篇幅的持有者。"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job
from app.domains.outline.constants import OUTLINE_MUTATING_JOB_TYPES
from app.domains.outline.errors import OutlineBusyError
from app.domains.outline.models import ProjectOutlineWriteLock

_MUTATING = frozenset(OUTLINE_MUTATING_JOB_TYPES)
_TERMINAL = frozenset(
    {
        JobStatus.SUCCEEDED.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELLED.value,
    }
)
_ACTIVE = frozenset(
    {
        JobStatus.PENDING.value,
        JobStatus.RUNNING.value,
    }
)


def is_outline_mutating_type(job_type: str | None) -> bool:
    return bool(job_type) and job_type in _MUTATING


def acquire_outline_write_lock(db: Session, project_id: str, job_id: str) -> None:
    """同事务 INSERT；冲突则 busy。使用 savepoint 避免污染外层事务。"""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        with db.begin_nested():
            db.add(
                ProjectOutlineWriteLock(
                    project_id=project_id,
                    job_id=job_id,
                    acquired_at=now,
                )
            )
            db.flush()
    except IntegrityError as exc:
        raise OutlineBusyError("目录写入任务进行中，请稍后再试") from exc


def acquire_human_outline_write_lock(db: Session, project_id: str, user_id: str) -> str:
    """人工写入临时占锁；返回 holder_id，须由 human_outline_write 统一提交/释放。"""
    holder_id = f"human:{user_id}:{uuid4().hex[:12]}"
    acquire_outline_write_lock(db, project_id, holder_id)
    return holder_id


@contextmanager
def human_outline_write(db: Session, project_id: str, user_id: str) -> Iterator[str]:
    """人工目录写入：先持久化占锁 → 业务（禁止自行 commit）→ 与精确释锁同事务提交。

    异常时 rollback 业务后，另开事务精确删除 holder，避免残留 human 锁。
    """
    holder = acquire_human_outline_write_lock(db, project_id, user_id)
    db.commit()
    try:
        yield holder
        release_outline_write_lock(db, job_id=holder)
        db.commit()
    except Exception:
        db.rollback()
        try:
            release_outline_write_lock(db, job_id=holder)
            db.commit()
        except Exception:
            db.rollback()
        raise


def release_outline_write_lock(
    db: Session,
    *,
    project_id: str | None = None,
    job_id: str | None = None,
) -> None:
    """释放写锁。

    传入 job_id/holder 时只做精确匹配删除，禁止回退按 project 删除（避免旧 Job 误删新锁）。
    仅当未传 job_id 时才可按 project_id 删除。
    """
    if job_id:
        row = db.scalars(
            select(ProjectOutlineWriteLock).where(ProjectOutlineWriteLock.job_id == job_id)
        ).first()
        if row is not None:
            db.delete(row)
        return
    if project_id:
        row = db.get(ProjectOutlineWriteLock, project_id)
        if row is not None:
            db.delete(row)


def release_outline_write_lock_for_job(
    db: Session,
    job_type: str | None,
    job_id: str,
    project_id: str | None,
) -> None:
    if not is_outline_mutating_type(job_type):
        return
    # 仅精确按 job_id；忽略 project_id 回退
    release_outline_write_lock(db, job_id=job_id)


def assert_no_outline_write_lock(db: Session, project_id: str) -> None:
    """若存在项目写锁则拒绝（遗留兼容；优先用 human_outline_write）。"""
    row = db.get(ProjectOutlineWriteLock, project_id)
    if row is not None:
        raise OutlineBusyError("目录写入任务进行中，请稍后再试")


def reacquire_outline_write_lock(db: Session, project_id: str, job_id: str) -> None:
    """管理员重试：同 job_id 已持锁则放行；无锁则 acquire；他 job 持锁则 busy。"""
    row = db.get(ProjectOutlineWriteLock, project_id)
    if row is not None:
        if row.job_id == job_id:
            return
        raise OutlineBusyError("目录写入任务进行中，请稍后再试")
    acquire_outline_write_lock(db, project_id, job_id)


def reconcile_stale_outline_write_locks(db: Session) -> int:
    """启动对账：孤锁清理 + 活跃 mutating Job 补锁。"""
    rows = list(db.scalars(select(ProjectOutlineWriteLock)).all())
    removed = 0
    for row in rows:
        holder = row.job_id or ""
        if holder.startswith("human:"):
            db.delete(row)
            removed += 1
            continue
        job = db.get(Job, holder)
        if job is None or job.status in _TERMINAL:
            db.delete(row)
            removed += 1
            continue
        if job.project_id and job.project_id != row.project_id:
            db.delete(row)
            removed += 1
            continue
        if not is_outline_mutating_type(job.type):
            db.delete(row)
            removed += 1
    # 活跃 mutating Job 无锁 → 补锁（修复「有 Job 无锁」）
    active_jobs = list(
        db.scalars(
            select(Job).where(
                Job.status.in_(tuple(_ACTIVE)),
                Job.type.in_(tuple(_MUTATING)),
            )
        ).all()
    )
    added = 0
    for job in active_jobs:
        if not job.project_id:
            continue
        existing = db.get(ProjectOutlineWriteLock, job.project_id)
        if existing is None:
            try:
                acquire_outline_write_lock(db, job.project_id, job.id)
                added += 1
            except OutlineBusyError:
                pass
        elif existing.job_id != job.id:
            # 锁指向其他持有者：若指向已终态/不存在则替换
            other = db.get(Job, existing.job_id) if existing.job_id else None
            if other is None or other.status in _TERMINAL or (
                existing.job_id or ""
            ).startswith("human:"):
                db.delete(existing)
                db.flush()
                try:
                    acquire_outline_write_lock(db, job.project_id, job.id)
                    added += 1
                except OutlineBusyError:
                    pass
    changed = removed + added
    if changed:
        db.commit()
    return changed
