"""项目级目录写锁：同项目同时仅允许一个改方向/树/篇幅的 Job。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.outline.constants import OUTLINE_MUTATING_JOB_TYPES
from app.domains.outline.errors import OutlineBusyError
from app.domains.outline.models import ProjectOutlineWriteLock

_MUTATING = frozenset(OUTLINE_MUTATING_JOB_TYPES)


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
    """人工目录写入前：若存在项目写锁则拒绝。"""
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
