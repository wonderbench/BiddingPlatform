"""Job 仓储：创建、查询、租约认领。"""

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.models import Job


def _utc_now() -> datetime:
    """SQLite 对 DateTime(timezone=True) 常回读为 naive；统一写 naive UTC。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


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

    def apply_pending_cancel(
        self,
        job: Job,
        *,
        error: str,
        result: dict | None = None,
    ) -> None:
        """pending → cancelled 并执行域 finalizer；调用方负责 flush/commit。"""
        from app.domains.jobs.cancel_finalize import finalize_cancelled_job

        now = _utc_now()
        job.cancel_requested = True
        job.status = JobStatus.CANCELLED.value
        job.error = error
        job.result_json = json.dumps(
            result if result is not None else {"outcome": "cancelled"},
            ensure_ascii=False,
        )
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        # 业务域 busy 须与 cancelled 同事务清理（Worker 不会再认领）
        finalize_cancelled_job(self._db, job)
        from app.domains.outline.write_lock import release_outline_write_lock_for_job

        release_outline_write_lock_for_job(
            self._db, job.type, job.id, job.project_id
        )

    def request_cancel(self, job_id: str, user_id: str) -> Job | None:
        """标记协作取消；pending 立即置 cancelled。返回 None 表示不可见。"""
        job = self.get_by_id_for_user(job_id, user_id)
        if job is None:
            return None
        if job.status == JobStatus.PENDING.value:
            self.apply_pending_cancel(job, error="用户取消")
        else:
            job.cancel_requested = True
            job.updated_at = _utc_now()
        self._db.flush()
        return job

    def list_active_for_project(self, project_id: str, job_types: list[str]) -> list[Job]:
        if not job_types:
            return []
        stmt = select(Job).where(
            Job.project_id == project_id,
            Job.type.in_(job_types),
            or_(
                Job.status == JobStatus.PENDING.value,
                Job.status == JobStatus.RUNNING.value,
            ),
        )
        return list(self._db.scalars(stmt).all())

    def find_by_idempotency(self, user_id: str, idempotency_key: str) -> Job | None:
        stmt = select(Job).where(
            Job.user_id == user_id,
            Job.idempotency_key == idempotency_key,
        )
        return self._db.scalars(stmt).first()

    def find_active(
        self,
        *,
        job_type: str,
        project_id: str | None,
        user_id: str | None = None,
    ) -> Job | None:
        """查找同类型未结束 Job，用于重复提交去重。"""
        stmt = select(Job).where(
            Job.type == job_type,
            or_(
                Job.status == JobStatus.PENDING.value,
                Job.status == JobStatus.RUNNING.value,
            ),
        )
        if project_id is not None:
            stmt = stmt.where(Job.project_id == project_id)
        elif user_id is not None:
            stmt = stmt.where(Job.user_id == user_id, Job.project_id.is_(None))
        else:
            return None
        return self._db.scalars(stmt.order_by(Job.created_at.desc())).first()

    def claim_next(self, worker_id: str, lease_seconds: int) -> Job | None:
        """认领一条 pending 或租约过期的 running Job。"""
        now = _utc_now()
        # 先取候选再在 Python 侧比较租约，避免 SQLite naive/aware 混比在 ORM 同步阶段崩溃
        candidates = self._db.scalars(
            select(Job)
            .where(
                or_(
                    Job.status == JobStatus.PENDING.value,
                    Job.status == JobStatus.RUNNING.value,
                )
            )
            .order_by(Job.created_at.asc())
            .limit(32)
        ).all()

        job: Job | None = None
        for cand in candidates:
            if cand.status == JobStatus.PENDING.value:
                job = cand
                break
            until = _as_naive_utc(cand.lease_until)
            if until is None or until < now:
                job = cand
                break
        if job is None:
            return None

        expected_status = job.status
        # naive UTC 上禁止 fromtimestamp（会按本地时区解释）；直接加 timedelta
        lease_until = now + timedelta(seconds=lease_seconds)
        # RUNNING 认领必须带租约过期条件，避免双 worker 同时通过 Python 侧检查后双增 attempts
        claim_filters = [Job.id == job.id, Job.status == expected_status]
        if expected_status == JobStatus.RUNNING.value:
            claim_filters.append(or_(Job.lease_until.is_(None), Job.lease_until < now))
        result = self._db.execute(
            update(Job)
            .where(*claim_filters)
            .values(
                status=JobStatus.RUNNING.value,
                lease_owner=worker_id,
                lease_until=lease_until,
                attempts=Job.attempts + 1,
                claim_generation=Job.claim_generation + 1,
                updated_at=now,
            ),
            execution_options={"synchronize_session": False},
        )
        if result.rowcount != 1:
            self._db.rollback()
            return None
        self._db.commit()
        self._db.refresh(job)
        return job

    def set_running_progress(
        self,
        job: Job,
        result_json: str,
        *,
        claim_generation: int | None = None,
    ) -> None:
        """流式过程写入中间 result，供 SSE/轮询读取；不改变 RUNNING。"""
        now = _utc_now()
        owner = job.lease_owner
        filters = [Job.id == job.id, Job.status == JobStatus.RUNNING.value]
        if owner:
            filters.append(Job.lease_owner == owner)
        if claim_generation is not None:
            filters.append(Job.claim_generation == claim_generation)
        result = self._db.execute(
            update(Job)
            .where(*filters)
            .values(result_json=result_json, updated_at=now),
            execution_options={"synchronize_session": False},
        )
        if result.rowcount != 1:
            self._db.rollback()
            return
        self._db.commit()
        job.result_json = result_json
        job.updated_at = now

    @staticmethod
    def _terminal_cas_filters(
        job: Job,
        *,
        claim_generation: int | None,
        require_not_cancelled: bool = False,
    ) -> list:
        """终态 CAS：RUNNING + 可选租约持有者 / 认领代数 / 未取消。"""
        filters = [Job.id == job.id, Job.status == JobStatus.RUNNING.value]
        owner = job.lease_owner
        if owner:
            filters.append(Job.lease_owner == owner)
        if claim_generation is not None:
            filters.append(Job.claim_generation == claim_generation)
        if require_not_cancelled:
            filters.append(Job.cancel_requested.is_(False))
        return filters

    def mark_succeeded(
        self,
        job: Job,
        result_json: str,
        *,
        claim_generation: int | None = None,
        allow_cancel_requested: bool = False,
    ) -> bool:
        """仅当前租约持有者可将 RUNNING 置为成功；无租约时保留测试直写路径。

        提供 claim_generation 时 CAS 代数；默认要求 cancel_requested=false。
        formal 发布后可用 allow_cancel_requested=True 忽略迟到取消。
        返回是否成功落终态。
        """
        now = _utc_now()
        owner = job.lease_owner

        if owner or claim_generation is not None:
            result = self._db.execute(
                update(Job)
                .where(
                    *self._terminal_cas_filters(
                        job,
                        claim_generation=claim_generation,
                        require_not_cancelled=not allow_cancel_requested,
                    )
                )
                .values(
                    status=JobStatus.SUCCEEDED.value,
                    result_json=result_json,
                    error=None,
                    lease_owner=None,
                    lease_until=None,
                    updated_at=now,
                ),
                execution_options={"synchronize_session": False},
            )
            if result.rowcount != 1:
                self._db.rollback()
                return False
            self._release_outline_lock(job)
            self._db.commit()
            self._db.refresh(job)
            return True
        if bool(getattr(job, "cancel_requested", False)) and not allow_cancel_requested:
            return False
        job.status = JobStatus.SUCCEEDED.value
        job.result_json = result_json
        job.error = None
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        self._release_outline_lock(job)
        self._db.commit()
        return True

    def renew_lease(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        """续租：仅当当前租约持有者与 status=running 时延长 lease_until。"""
        now = _utc_now()
        lease_until = now + timedelta(seconds=lease_seconds)
        result = self._db.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.lease_owner == worker_id,
                Job.status == JobStatus.RUNNING.value,
            )
            .values(lease_until=lease_until, updated_at=now),
            execution_options={"synchronize_session": False},
        )
        if result.rowcount != 1:
            self._db.rollback()
            return False
        self._db.commit()
        return True

    def _release_outline_lock(self, job: Job) -> None:
        from app.domains.outline.write_lock import release_outline_write_lock_for_job

        release_outline_write_lock_for_job(
            self._db, job.type, job.id, job.project_id
        )

    def _finalize_failed(self, job: Job) -> None:
        """终态失败：释放目录写锁并同步域侧状态（如项目解析状态）。"""
        from app.domains.jobs.cancel_finalize import finalize_failed_job

        finalize_failed_job(self._db, job)
        self._release_outline_lock(job)

    def mark_cancelled(
        self,
        job: Job,
        error: str = "用户取消",
        *,
        claim_generation: int | None = None,
    ) -> None:
        """终端取消：不重试；result.outcome=cancelled。"""
        now = _utc_now()
        result_json = json.dumps({"outcome": "cancelled"}, ensure_ascii=False)
        owner = job.lease_owner
        if owner or claim_generation is not None:
            result = self._db.execute(
                update(Job)
                .where(
                    *self._terminal_cas_filters(job, claim_generation=claim_generation)
                )
                .values(
                    status=JobStatus.CANCELLED.value,
                    error=error,
                    result_json=result_json,
                    lease_owner=None,
                    lease_until=None,
                    updated_at=now,
                ),
                execution_options={"synchronize_session": False},
            )
            if result.rowcount != 1:
                self._db.rollback()
                return
            # 终态再清一次 busy：覆盖 running 取消后 Worker 又置 generating 的窗口
            from app.domains.jobs.cancel_finalize import finalize_cancelled_job

            finalize_cancelled_job(self._db, job)
            self._release_outline_lock(job)
            self._db.commit()
            self._db.refresh(job)
            return
        job.status = JobStatus.CANCELLED.value
        job.error = error
        job.result_json = result_json
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        from app.domains.jobs.cancel_finalize import finalize_cancelled_job

        finalize_cancelled_job(self._db, job)
        self._release_outline_lock(job)
        self._db.commit()

    def mark_failed(
        self,
        job: Job,
        error: str,
        *,
        claim_generation: int | None = None,
    ) -> None:
        now = _utc_now()
        owner = job.lease_owner
        if owner or claim_generation is not None:
            result = self._db.execute(
                update(Job)
                .where(
                    *self._terminal_cas_filters(job, claim_generation=claim_generation)
                )
                .values(
                    status=JobStatus.FAILED.value,
                    error=error,
                    lease_owner=None,
                    lease_until=None,
                    updated_at=now,
                ),
                execution_options={"synchronize_session": False},
            )
            if result.rowcount != 1:
                self._db.rollback()
                return
            self._finalize_failed(job)
            self._db.commit()
            self._db.refresh(job)
            return
        job.status = JobStatus.FAILED.value
        job.error = error
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        self._finalize_failed(job)
        self._db.commit()

    def mark_failed_or_retry(
        self,
        job: Job,
        error: str,
        max_attempts: int,
        *,
        claim_generation: int | None = None,
    ) -> None:
        """未达最大认领次数则回到 pending 等待重试，否则终端失败。

        用户取消（cancel_requested / 错误文案含「用户取消」）置 cancelled，不重试。
        """
        if bool(getattr(job, "cancel_requested", False)) or "用户取消" in (error or ""):
            self.mark_cancelled(job, error, claim_generation=claim_generation)
            return
        now = _utc_now()
        next_status = (
            JobStatus.PENDING.value
            if job.attempts < max_attempts
            else JobStatus.FAILED.value
        )
        owner = job.lease_owner
        if owner or claim_generation is not None:
            result = self._db.execute(
                update(Job)
                .where(
                    *self._terminal_cas_filters(job, claim_generation=claim_generation)
                )
                .values(
                    status=next_status,
                    error=error,
                    lease_owner=None,
                    lease_until=None,
                    updated_at=now,
                ),
                execution_options={"synchronize_session": False},
            )
            if result.rowcount != 1:
                self._db.rollback()
                return
            if next_status == JobStatus.FAILED.value:
                self._finalize_failed(job)
            self._db.commit()
            self._db.refresh(job)
            return
        job.error = error
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = now
        job.status = next_status
        if next_status == JobStatus.FAILED.value:
            self._finalize_failed(job)
        self._db.commit()
