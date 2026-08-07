"""标书审核 DTO。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AuditProjectCreateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=255)


class AuditProjectPublic(BaseModel):
    id: str
    name: str
    status: str
    step: int
    tender_name: str | None
    bid_name: str | None
    check_types: list[Literal["content", "seal"]] | None
    risk_count: int
    framework: dict | None
    report_summary: dict | None
    owner_nickname: str | None
    created_at: datetime
    updated_at: datetime


class AuditFindingPublic(BaseModel):
    id: str
    project_id: str
    severity: str
    category: str
    title: str
    detail: str
    suggestion: str
    status: str
    created_at: datetime


class AuditReportPublic(BaseModel):
    project_id: str
    risk_count: int
    summary: dict
    findings: list[AuditFindingPublic]
    by_severity: dict[str, int]
