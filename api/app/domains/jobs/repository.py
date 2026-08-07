"""Job 仓储：创建、查询、租约认领。"""

from datetime import datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job


class JobRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def add(self, job: Job) -> Job:
        self._db.add(job)
        self._db.flush()
        return job

    def get_by_id(self, job_id: str) -> Job | None:
        return self._db.get(Job, job_id)

    def get_by_id_for_user(self, job_id: str, user_id: str) -> Job | None:
        stmt = select(Job).where(Job.id == job_id, Job.user_id == user_id)
        return self._db.scalars(stmt).first()

    def claim_next(self, worker_id: str, lease_seconds: int) -> Job | None:
        """认领一条 pending 或租约过期的 running Job。"""
        now = datetime.now(timezone.utc)
        stmt = (
            select(Job)
            .where(
                or_(
                    Job.status == JobStatus.PENDING.value,
                    (Job.status == JobStatus.RUNNING.value)
                    & ((Job.lease_until.is_(None)) | (Job.lease_until < now)),
                )
            )
            .order_by(Job.created_at.asc())
            .limit(1)
        )
        job = self._db.scalars(stmt).first()
        if job is None:
            return None

        lease_until = datetime.fromtimestamp(now.timestamp() + lease_seconds, tz=timezone.utc)
        result = self._db.execute(
            update(Job)
            .where(
                Job.id == job.id,
                or_(
                    Job.status == JobStatus.PENDING.value,
                    (Job.status == JobStatus.RUNNING.value)
                    & ((Job.lease_until.is_(None)) | (Job.lease_until < now)),
                ),
            )
            .values(
                status=JobStatus.RUNNING.value,
                lease_owner=worker_id,
                lease_until=lease_until,
                attempts=Job.attempts + 1,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            self._db.rollback()
            return None
        self._db.commit()
        self._db.refresh(job)
        return job

    def mark_succeeded(self, job: Job, result_json: str) -> None:
        now = datetime.now(timezone.utc)
        job.status = JobStatus.SUCCEEDED.value
        job.result_json = result_json
        job.error = None
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        self._db.commit()

    def renew_lease(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        """续租：仅当当前租约持有者与 status=running 时延长 lease_until。"""
        now = datetime.now(timezone.utc)
        lease_until = datetime.fromtimestamp(
            now.timestamp() + lease_seconds,
            tz=timezone.utc,
        )
        result = self._db.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.lease_owner == worker_id,
                Job.status == JobStatus.RUNNING.value,
            )
            .values(lease_until=lease_until, updated_at=now)
        )
        if result.rowcount != 1:
            self._db.rollback()
            return False
        self._db.commit()
        return True

    def mark_failed(self, job: Job, error: str) -> None:
        now = datetime.now(timezone.utc)
        job.status = JobStatus.FAILED.value
        job.error = error
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        self._db.commit()

    def mark_failed_or_retry(self, job: Job, error: str, max_attempts: int) -> None:
        """未达最大认领次数则回到 pending 等待重试，否则终端失败。"""
        now = datetime.now(timezone.utc)
        job.error = error
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        if job.attempts < max_attempts:
            job.status = JobStatus.PENDING.value
        else:
            job.status = JobStatus.FAILED.value
        self._db.commit()
