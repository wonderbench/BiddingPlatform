"""Job 租约 fencing：续租失败或易主后禁止写回正式结果。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import Lock

from sqlalchemy.orm import Session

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
    """正式发布前核验：未标记丢失；已认领任务须仍为 running、未取消且代数一致。

    测试直调 handler（未 claim、claim_generation=0 且无 lease_owner）跳过租约检查。
    """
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


def require_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    """正式写回前：仅用不可变 claim 代数做 fencing，禁止再读 ORM claim_generation。"""
    assert_can_publish(db, job, claim_generation=claim.claim_generation)
