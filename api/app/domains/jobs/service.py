"""Job 用例。"""

import json
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobOutcome, JobStatus
from app.domains.jobs.errors import JobCancelError, JobNotFoundError
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput, JobPublic
from app.domains.auth.models import User
from app.domains.projects.access import assert_project_access

_PRIVATE_RESULT_FILE_FIELDS = frozenset({"path", "paths", "markdown_path"})


class JobService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._jobs = JobRepository(db)

    def create_job(self, payload: JobCreateInput, *, commit: bool = True) -> Job:
        payload_json = json.dumps(payload.payload, ensure_ascii=False)
        idem = (payload.idempotency_key or "").strip() or None

        # 显式幂等键：同用户命中即复用（含已结束任务，避免双击重跑）
        if idem and payload.user_id:
            hit = self._jobs.find_by_idempotency(payload.user_id, idem)
            if hit is not None:
                return hit

        # 同项目同类型且 payload 相同的未结束任务复用，避免双击重复排队
        if payload.project_id:
            existing = self._jobs.find_active(
                job_type=payload.type,
                project_id=payload.project_id,
            )
            if existing is not None and (existing.payload_json or "{}") == payload_json:
                return existing

        job = Job(
            id=str(uuid4()),
            type=payload.type,
            project_id=payload.project_id,
            user_id=payload.user_id,
            payload_json=payload_json,
            status=JobStatus.PENDING.value,
            attempts=0,
            cancel_requested=False,
            idempotency_key=idem,
            claim_generation=0,
        )
        self._jobs.add(job)
        if commit:
            self._db.commit()
            self._db.refresh(job)
        else:
            self._db.flush()
        return job

    def get_job_for_user(self, user_id: str, job_id: str) -> JobPublic:
        job = self._jobs.get_by_id_for_user(job_id, user_id)
        if job is None:
            raise JobNotFoundError()
        return self.to_public(job)

    def get_project_job(self, user: User, project_id: str, job_id: str) -> JobPublic:
        assert_project_access(self._db, user, project_id, write=False)
        job = self._jobs.get_by_id(job_id)
        if job is None or job.project_id != project_id:
            raise JobNotFoundError()
        return self.to_public(job)

    def request_cancel(self, user_id: str, job_id: str) -> JobPublic:
        """请求协作取消。

        仅 pending/running 可取消；pending 立即 cancelled；running 协作终止后 cancelled。
        目录等流式任务在 SSE 增量间隙可中断；正文叶子循环在节点间隙生效。
        """
        from app.domains.jobs.cancel_finalize import finalize_cancelled_job
        from app.domains.jobs.enums import JobType

        job = self._jobs.get_by_id_for_user(job_id, user_id)
        if job is None:
            raise JobNotFoundError()
        if job.status not in (JobStatus.PENDING.value, JobStatus.RUNNING.value):
            raise JobCancelError("仅进行中的任务可取消")
        updated = self._jobs.request_cancel(job_id, user_id)
        if updated is None:
            raise JobNotFoundError()
        # running 仅置 cancel_requested；正文类提前清 generating，便于随后继续生成
        if updated.status == JobStatus.RUNNING.value and updated.type in (
            JobType.WRITE_CHAPTERS.value,
            JobType.REWRITE_CHAPTER.value,
        ):
            finalize_cancelled_job(self._db, updated)
        self._db.commit()
        self._db.refresh(updated)
        return self.to_public(updated)

    @staticmethod
    def _to_public_result(value: Any) -> Any:
        """移除 Job 结果中的内部文件位置，下载和 Markdown 读取须走受鉴权接口。"""
        if isinstance(value, dict):
            return {
                key: JobService._to_public_result(item)
                for key, item in value.items()
                if key not in _PRIVATE_RESULT_FILE_FIELDS
            }
        if isinstance(value, list):
            return [JobService._to_public_result(item) for item in value]
        return value

    @staticmethod
    def to_public(job: Job) -> JobPublic:
        result: dict[str, Any] | None = None
        if job.result_json:
            try:
                parsed = json.loads(job.result_json)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                result = JobService._to_public_result(parsed)
        outcome: JobOutcome | None = None
        if isinstance(result, dict):
            raw_out = result.get("outcome")
            if isinstance(raw_out, str):
                try:
                    outcome = JobOutcome(raw_out)
                except ValueError:
                    outcome = None
        if outcome is None:
            if job.status == JobStatus.CANCELLED.value:
                outcome = JobOutcome.CANCELLED
            elif job.status == JobStatus.FAILED.value:
                outcome = JobOutcome.FAILED
            elif job.status == JobStatus.SUCCEEDED.value:
                outcome = JobOutcome.SUCCEEDED
        return JobPublic(
            id=job.id,
            type=job.type,
            project_id=job.project_id,
            user_id=job.user_id,
            status=JobStatus(job.status),
            outcome=outcome,
            attempts=job.attempts,
            error=job.error,
            result=result,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
