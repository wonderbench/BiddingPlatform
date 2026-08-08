"""项目请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class ProjectCreateRequest(BaseModel):
    """通用创建不含工作流字段；步骤仅由解析/规划/目录/正文确认用例推进。"""

    title: str = Field(..., min_length=1, max_length=200)
    biz_type: str = Field(default="其他", max_length=32)
    appellation: str | None = Field(default=None, max_length=64)
    knowledge_ids: list[str] = Field(default_factory=list)


class ProjectUpdateRequest(BaseModel):
    """通用 PATCH 不含 current_step / parse_status，防止客户端跳步。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    biz_type: str | None = Field(default=None, max_length=32)
    appellation: str | None = Field(default=None, max_length=64)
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


class ProjectRollbackRequest(BaseModel):
    """回退到更早步骤；仅允许 extract / plan / outline。"""

    to: str = Field(..., pattern="^(extract|plan|outline)$")


class ProjectRollbackResponse(BaseModel):
    project_id: str
    from_step: str
    to_step: str
    cancelled_jobs: int
    cleared_chapters: int
    cleared_outline: bool
    cleared_plan: bool
