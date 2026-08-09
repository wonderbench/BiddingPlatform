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
    """人工写入临时占锁；返回 holder_id，须在 finally 中 release。"""
    holder_id = f"human:{user_id}:{uuid4().hex[:12]}"
    acquire_outline_write_lock(db, project_id, holder_id)
    return holder_id


@contextmanager
def human_outline_write(db: Session, project_id: str, user_id: str) -> Iterator[str]:
    """人工目录写入：原子占锁 → 业务 → 释放。"""
    holder = acquire_human_outline_write_lock(db, project_id, user_id)
    try:
        yield holder
    finally:
        release_outline_write_lock(db, project_id=project_id, job_id=holder)


def release_outline_write_lock(
    db: Session,
    *,
    project_id: str | None = None,
    job_id: str | None = None,
) -> None:
    """按 job 优先、否则 project 释放；不存在则 no-op。"""
    row = None
    if job_id:
        row = db.scalars(
            select(ProjectOutlineWriteLock).where(ProjectOutlineWriteLock.job_id == job_id)
        ).first()
    if row is None and project_id:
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
    release_outline_write_lock(db, project_id=project_id, job_id=job_id)


def assert_no_outline_write_lock(db: Session, project_id: str) -> None:
    """人工目录写入前：若存在项目写锁则拒绝（遗留兼容；优先用 acquire_human）。"""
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
    """启动对账：锁对应 Job 已终态或不存在，或 human 持有者超时策略——删孤锁。"""
    rows = list(db.scalars(select(ProjectOutlineWriteLock)).all())
    removed = 0
    for row in rows:
        holder = row.job_id or ""
        if holder.startswith("human:"):
            # 人工锁不应跨请求存活；启动时一律清理
            db.delete(row)
            removed += 1
            continue
        job = db.get(Job, holder)
        if job is None or job.status in _TERMINAL:
            db.delete(row)
            removed += 1
    if removed:
        db.commit()
    return removed
