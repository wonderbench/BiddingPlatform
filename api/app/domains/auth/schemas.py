"""鉴权请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    """注册已关闭；保留 schema 供契约兼容。"""

    username: str | None = Field(default=None, max_length=32)
    password: str | None = Field(default=None, max_length=72)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=32)
    password: str = Field(..., min_length=6, max_length=72)


class TokenData(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserPublic(BaseModel):
    id: str
    username: str
    nickname: str | None
    role: str
    avatar_url: str | None
    must_change_password: bool = False
    last_login_at: datetime | None = None
    created_at: datetime


class UserUpdateRequest(BaseModel):
    nickname: str | None = Field(default=None, max_length=64)


class PasswordChangeRequest(BaseModel):
    old_password: str = Field(..., min_length=6, max_length=72)
    new_password: str = Field(..., min_length=6, max_length=72)


class WorkSummaryResponse(BaseModel):
    recent_projects: list[dict]
    active_jobs: list[dict]
    failed_jobs: list[dict]
    last_login_at: datetime | None = None


class IntegrationTokenCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    scopes: list[str] = Field(..., min_length=1, max_length=12)
    expires_in_days: int = Field(default=30, ge=1, le=90)


class IntegrationTokenPublic(BaseModel):
    id: str
    project_id: str
    name: str
    scopes: list[str]
    expires_at: datetime
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class IntegrationTokenCreatePublic(IntegrationTokenPublic):
    token: str
