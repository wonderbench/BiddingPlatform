"""Job 用例。"""

import json
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.errors import JobNotFoundError
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput, JobPublic


class JobService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._jobs = JobRepository(db)

    def create_job(self, payload: JobCreateInput) -> Job:
        job = Job(
            id=str(uuid4()),
            type=payload.type,
            project_id=payload.project_id,
            user_id=payload.user_id,
            payload_json=json.dumps(payload.payload, ensure_ascii=False),
            status=JobStatus.PENDING.value,
            attempts=0,
        )
        self._jobs.add(job)
        self._db.commit()
        self._db.refresh(job)
        return job

    def get_job_for_user(self, user_id: str, job_id: str) -> JobPublic:
        job = self._jobs.get_by_id_for_user(job_id, user_id)
        if job is None:
            raise JobNotFoundError()
        return self.to_public(job)

    @staticmethod
    def to_public(job: Job) -> JobPublic:
        result: dict[str, Any] | None = None
        if job.result_json:
            try:
                result = json.loads(job.result_json)
            except json.JSONDecodeError:
                result = {"raw": job.result_json}
        return JobPublic(
            id=job.id,
            type=job.type,
            project_id=job.project_id,
            user_id=job.user_id,
            status=job.status,
            attempts=job.attempts,
            error=job.error,
            result=result,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
