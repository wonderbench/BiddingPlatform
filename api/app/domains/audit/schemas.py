"""标书审核 DTO。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AuditProjectCreateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=255)


class AuditFrameworkUpdateRequest(BaseModel):
    framework: dict


class AuditFrameworkConfirmRequest(BaseModel):
    framework: dict | None = None


class AuditProjectPublic(BaseModel):
    id: str
    name: str
    status: str
    step: int
    source_project_id: str | None = None
    tender_name: str | None
    bid_name: str | None
    check_types: list[Literal["content", "seal"]] | None
    risk_count: int
    framework: dict | None
    framework_confirmed_at: datetime | None = None
    framework_source: str | None = None
    extract_job_id: str | None = None
    check_job_id: str | None = None
    report_ready: bool = False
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
    chapter_title: str | None = None
    status: str
    review_note: str | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    created_at: datetime


class AuditFindingUpdateRequest(BaseModel):
    status: Literal["open", "resolved", "ignored"]
    review_note: str | None = Field(default=None, max_length=2000)


class AuditReportPublic(BaseModel):
    project_id: str
    source_project_id: str | None = None
    risk_count: int
    summary: dict
    findings: list[AuditFindingPublic]
    by_severity: dict[str, int]
