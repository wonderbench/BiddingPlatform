"""管理端 API DTO。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AdminUserItem(BaseModel):
    id: str
    username: str
    role: str
    nickname: str | None
    is_active: bool = True
    must_change_password: bool = False
    last_login_at: datetime | None = None
    token_version: int = 0


class AdminUserCreateRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=32)
    password: str = Field(..., min_length=6, max_length=72)
    role: str = Field(..., min_length=1, max_length=16)
    nickname: str | None = Field(default=None, max_length=64)


class AdminUserUpdateRequest(BaseModel):
    is_active: bool | None = None
    nickname: str | None = Field(default=None, max_length=64)
    role: str | None = Field(default=None, min_length=1, max_length=16)
    must_change_password: bool | None = None


class AdminResetPasswordRequest(BaseModel):
    password: str = Field(..., min_length=6, max_length=72)


class UsageAggregateItem(BaseModel):
    user_id: str | None
    username: str | None
    job_count: int
    llm_calls: int
    total_tokens: int
    est_cost_cny: float = 0.0
    avg_ttft_ms: float | None = None
    last_active_at: datetime | None


class UsageAggregateResponse(BaseModel):
    items: list[UsageAggregateItem]


class UsageLogItem(BaseModel):
    id: str
    user_id: str | None
    username: str | None
    project_id: str | None
    job_id: str | None
    provider: str | None
    model: str | None
    operation: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    status: str
    error_code: str | None
    duration_ms: int | None = None
    ttft_ms: int | None = None
    est_cost_cny: float | None = None
    prompt_key: str | None = None
    prompt_version: str | None = None
    retries: int = 0
    fallback: str | None = None
    created_at: datetime


class UsageLogListResponse(BaseModel):
    items: list[UsageLogItem]
    total: int
    page: int
    page_size: int


class ActivityLogItem(BaseModel):
    id: str
    actor_user_id: str | None
    actor_username: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    project_id: str | None
    summary: str
    ip: str | None
    created_at: datetime


class ActivityLogListResponse(BaseModel):
    items: list[ActivityLogItem]
    total: int
    page: int
    page_size: int


class JobSummaryItem(BaseModel):
    user_id: str | None
    status: str
    type: str
    count: int


class JobSummaryResponse(BaseModel):
    items: list[JobSummaryItem]
    worker_heartbeat: dict[str, Any] | None = None


class AdminJobItem(BaseModel):
    id: str
    type: str
    project_id: str | None
    user_id: str | None
    status: str
    attempts: int
    error: str | None
    cancel_requested: bool = False
    lease_owner: str | None = None
    lease_until: datetime | None = None
    claim_generation: int = 0
    queue_age_sec: int | None = None
    result: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class AdminJobListResponse(BaseModel):
    items: list[AdminJobItem]
    total: int
    page: int
    page_size: int
    worker_heartbeat: dict[str, Any] | None = None


class MissingFileIssuePublic(BaseModel):
    kind: str
    record_id: str
    project_id: str | None
    path: str


class StorageIntegrityPublic(BaseModel):
    checked: int
    missing_count: int
    missing: list[MissingFileIssuePublic]
