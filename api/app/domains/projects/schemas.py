"""项目请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.domains.projects.enums import ProjectStep


class ProjectCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    biz_type: str = Field(default="其他", max_length=32)
    appellation: str | None = Field(default=None, max_length=64)
    current_step: ProjectStep = ProjectStep.DRAFT


class ProjectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    biz_type: str | None = Field(default=None, max_length=32)
    appellation: str | None = Field(default=None, max_length=64)
    current_step: ProjectStep | None = None
    parse_status: str | None = Field(default=None, max_length=32)


class ProjectPublic(BaseModel):
    id: str
    title: str
    biz_type: str
    appellation: str | None
    current_step: str
    parse_status: str | None
    created_at: datetime
    updated_at: datetime
