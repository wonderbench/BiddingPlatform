"""管理端 API DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class AdminUserItem(BaseModel):
    id: str
    username: str
    role: str
    nickname: str | None
    is_active: bool = True
    must_change_password: bool = False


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


class UsageAggregateItem(BaseModel):
    user_id: str | None
    username: str | None
    job_count: int
    llm_calls: int
    total_tokens: int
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
