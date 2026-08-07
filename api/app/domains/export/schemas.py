"""导出 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class ExportStartResponse(BaseModel):
    job_id: str
    export_id: str


class ExportStartRequest(BaseModel):
    blind_mode: bool = False


class ExportPublic(BaseModel):
    id: str
    project_id: str
    status: str
    path: str | None = None
    error: str | None = None
    created_at: datetime
    download_ready: bool = Field(
        description="status=succeeded 且文件已落盘时为 true",
    )
