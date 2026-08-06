"""规划 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class PlanGenerateRequest(BaseModel):
    model_ref: str | None = Field(default=None, max_length=80)


class PlanGenerateResponse(BaseModel):
    job_id: str


class PlanSaveRequest(BaseModel):
    content_md: str = Field(default="", max_length=500_000)
    confirmed: bool | None = None


class PlanPublic(BaseModel):
    project_id: str
    content_md: str
    model_ref: str | None
    confirmed: bool
    updated_at: datetime | None
