"""项目请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.domains.projects.enums import ProjectStep
from app.domains.parse.enums import ParseStatus


class ProjectCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    biz_type: str = Field(default="其他", max_length=32)
    appellation: str | None = Field(default=None, max_length=64)
    current_step: ProjectStep = ProjectStep.DRAFT
    knowledge_ids: list[str] = Field(default_factory=list)


class ProjectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    biz_type: str | None = Field(default=None, max_length=32)
    appellation: str | None = Field(default=None, max_length=64)
    current_step: ProjectStep | None = None
    parse_status: ParseStatus | None = None
    knowledge_ids: list[str] | None = None


class ProjectPublic(BaseModel):
    id: str
    title: str
    biz_type: str
    appellation: str | None
    current_step: str
    parse_status: str | None
    knowledge_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
