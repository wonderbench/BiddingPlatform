"""导出 DTO。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.domains.export.enums import ExportProfile


class ExportOptions(BaseModel):
    """写入 DOCX 的排版选项；由预设灌默认值，可被高级项覆盖。"""

    profile: ExportProfile = ExportProfile.NORMAL
    font_cn: Literal["宋体", "黑体", "仿宋", "楷体"] = "宋体"
    body_font_size_pt: float = Field(default=12, ge=9, le=42)
    line_height: float = Field(default=1.5, ge=1.0, le=3.0)
    margin_mm: float = Field(default=25, ge=10, le=40)
    page_numbers: bool = True
    include_static_toc: bool = True
    header_text: str | None = Field(default=None, max_length=200)
    blind_mode: bool = False


class ExportStartRequest(BaseModel):
    """启动导出。options 优先；blind_mode 保留兼容旧前端。"""

    blind_mode: bool = False
    options: ExportOptions | None = None
    # 为 true 时把本次 options 写入项目导出偏好
    save_as_prefs: bool = False


class ExportStartResponse(BaseModel):
    job_id: str
    export_id: str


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
    profile: str | None = None
    blind_mode: bool = False
    options: ExportOptions | None = None


class ExportListPublic(BaseModel):
    items: list[ExportPublic]


class ExportPrefsPublic(BaseModel):
    options: ExportOptions


class ExportPrefsUpdateRequest(BaseModel):
    options: ExportOptions


class ExportCheckItem(BaseModel):
    id: str
    ok: bool
    message: str


class ExportPreflightPublic(BaseModel):
    checks: list[ExportCheckItem]
    blind_hits: list[str] = Field(default_factory=list)
    can_export: bool = True
