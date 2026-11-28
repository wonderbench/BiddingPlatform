"""Job DTO。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.domains.jobs.enums import JobOutcome, JobStatus


class JobPublic(BaseModel):
    id: str
    type: str
    project_id: str | None
    user_id: str | None
    status: JobStatus
    # 与 status 配合：批写部分失败时 status=succeeded 且 outcome=succeeded_with_errors
    outcome: JobOutcome | None = None
    attempts: int
    error: str | None
    result: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class JobCreateInput(BaseModel):
    type: str = Field(min_length=1, max_length=32)
    project_id: str | None = None
    user_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=64)


class JobListPublic(BaseModel):
    """项目 Job 列表（进行中任务恢复用）。"""

    items: list[JobPublic]
