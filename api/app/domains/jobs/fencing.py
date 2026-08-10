"""Job 租约 fencing：续租失败或易主后禁止写回正式结果。"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job

logger = logging.getLogger(__name__)

_lock = Lock()
# 同进程内：续租失败时标记，handler 发布前检查
_lost_job_ids: set[str] = set()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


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
    now = _utc_now()
    until = row.lease_until
    if until is not None:
        if until.tzinfo is not None:
            until = until.astimezone(timezone.utc).replace(tzinfo=None)
        if until <= now:
            raise LeaseLostError("任务租约已过期，放弃写回")


def cas_claim_for_publish(
    db: Session,
    claim: ExecutionClaim,
    *,
    lease_seconds: int | None = None,
) -> None:
    """事务内 CAS：校验未过期租约并原子续期；失败则放弃写回。

    条件：running + 未取消 + claim_generation + lease_owner + (lease_until IS NULL OR > now)。
    测试直调（无 lease_owner 且 claim_generation=0）跳过。
    """
    if is_lease_lost(claim.job_id):
        raise LeaseLostError()
    claimed = bool(claim.lease_owner) or int(claim.claim_generation or 0) > 0
    if not claimed:
        return
    if lease_seconds is None:
        from app.core.config import get_settings

        lease_seconds = int(get_settings().JOB_LEASE_SECONDS)
    now = _utc_now()
    new_until = now + timedelta(seconds=max(1, int(lease_seconds)))
    stmt = (
        update(Job)
        .where(
            Job.id == claim.job_id,
            Job.status == JobStatus.RUNNING.value,
            Job.cancel_requested.is_(False),
            Job.claim_generation == int(claim.claim_generation),
            Job.lease_owner == claim.lease_owner,
            or_(Job.lease_until.is_(None), Job.lease_until > now),
        )
        .values(lease_until=new_until, updated_at=now)
    )
    result = db.execute(stmt)
    if int(result.rowcount or 0) != 1:
        raise LeaseLostError("任务租约 CAS 失败，放弃写回")


def require_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    """正式写回前：事务内 claim CAS（含未过期校验与续期）。"""
    del job
    cas_claim_for_publish(db, claim)


def read_job_result_dict(job: Job) -> dict:
    try:
        parsed = json.loads(job.result_json or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def job_already_formally_published(job: Job, *, phase: str | None = None) -> bool:
    data = read_job_result_dict(job)
    if not data.get("formal_published"):
        return False
    if phase is None:
        return True
    return data.get("publish_phase") == phase


def resume_formal_result(job: Job, *, phase: str) -> dict | None:
    """已正式发布则返回收口结果，供新 Worker 跳过模型/重写。"""
    if not job_already_formally_published(job, phase=phase):
        return None
    data = read_job_result_dict(job)
    return {
        **data,
        "formal_published": True,
        "publish_phase": phase,
        "resumed_from": phase,
    }


def write_publication_receipt(
    job: Job,
    claim: ExecutionClaim,
    *,
    phase: str,
    extra: dict | None = None,
) -> dict:
    """在当前事务内把发布凭据写入 job.result_json（不 commit）。"""
    existing = read_job_result_dict(job)
    receipt = {
        "claim_generation": int(claim.claim_generation),
        "lease_owner": claim.lease_owner,
        "published_at": _utc_now().isoformat(timespec="seconds"),
        "phase": phase,
    }
    merged = {
        **existing,
        **(extra or {}),
        "formal_published": True,
        "publish_phase": phase,
        "publication_receipt": receipt,
        "partial": False,
    }
    job.result_json = json.dumps(merged, ensure_ascii=False)
    return merged
