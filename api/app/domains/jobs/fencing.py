"""Job 租约 fencing：续租失败或易主后禁止写回正式结果。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import Lock

from sqlalchemy import update
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job

logger = logging.getLogger(__name__)

_lock = Lock()
# 同进程内：续租失败时标记，handler 发布前检查
_lost_job_ids: set[str] = set()


@dataclass(frozen=True)
class ExecutionClaim:
    """Worker 认领后的执行凭证：终态 CAS 与 publish fencing 共用代数。"""

    job_id: str
    claim_generation: int
    lease_owner: str | None = None

    @classmethod
    def from_job(cls, job: Job) -> ExecutionClaim:
        return cls(
            job_id=job.id,
            claim_generation=int(job.claim_generation or 0),
            lease_owner=job.lease_owner,
        )


class LeaseLostError(Exception):
    """租约已丢失，应放弃业务写回。"""

    def __init__(self, message: str = "任务租约已丢失，已停止写回正式结果") -> None:
        self.message = message
        super().__init__(message)


def mark_lease_lost(job_id: str) -> None:
    with _lock:
        _lost_job_ids.add(job_id)
    logger.warning("job lease marked lost id=%s", job_id)


def clear_lease_lost(job_id: str) -> None:
    with _lock:
        _lost_job_ids.discard(job_id)


def is_lease_lost(job_id: str) -> bool:
    with _lock:
        return job_id in _lost_job_ids


def assert_can_publish(db: Session, job: Job, *, claim_generation: int | None = None) -> None:
    """遗留 SELECT 门禁（仅兼容旧测试）；正式写回请用 require_publish / cas_claim_for_publish。"""
    if is_lease_lost(job.id):
        raise LeaseLostError()
    row = db.get(Job, job.id)
    if row is None:
        raise LeaseLostError("任务不存在")
    db.refresh(row)
    claimed = bool(row.lease_owner) or int(row.claim_generation or 0) > 0
    if not claimed:
        return
    if row.cancel_requested:
        raise LeaseLostError("任务已请求取消，放弃写回")
    if row.status != JobStatus.RUNNING.value:
        raise LeaseLostError(f"任务状态为 {row.status}，放弃写回")
    if claim_generation is not None and int(row.claim_generation or 0) != int(claim_generation):
        raise LeaseLostError("任务已被其他 Worker 重新认领，放弃写回")


def cas_claim_for_publish(db: Session, claim: ExecutionClaim) -> None:
    """事务内 CAS：正式领域写入前必须成功；失败则放弃写回。

    条件：status=running AND cancel_requested=false AND claim_generation AND lease_owner。
    测试直调（无 lease_owner 且 claim_generation=0）跳过。
    """
    if is_lease_lost(claim.job_id):
        raise LeaseLostError()
    claimed = bool(claim.lease_owner) or int(claim.claim_generation or 0) > 0
    if not claimed:
        return
    stmt = (
        update(Job)
        .where(
            Job.id == claim.job_id,
            Job.status == JobStatus.RUNNING.value,
            Job.cancel_requested.is_(False),
            Job.claim_generation == int(claim.claim_generation),
            Job.lease_owner == claim.lease_owner,
        )
        .values(updated_at=func.now())
    )
    result = db.execute(stmt)
    if int(result.rowcount or 0) != 1:
        raise LeaseLostError("任务租约 CAS 失败，放弃写回")


def require_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    """正式写回前：事务内 claim CAS（禁止仅靠 SELECT 门禁）。"""
    del job  # 以不可变 claim 为准，避免 ORM 脏读
    cas_claim_for_publish(db, claim)
