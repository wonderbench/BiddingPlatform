"""导出 DTO。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domains.export.enums import ExportProfile

FontCn = Literal["宋体", "黑体", "仿宋", "楷体"]
PaperSize = Literal["a4", "letter"]
TocLeader = Literal["dots", "none", "dash"]
TocMode = Literal["none", "visible_outline", "word_field"]
PageAlign = Literal["left", "center", "right"]
PageFormat = Literal["numeric", "cn_page"]
HeadingAlign = Literal["left", "center"]


class HeadingStyleOptions(BaseModel):
    """单级标题样式；缺省继承正文。"""

    font_cn: FontCn | None = None
    size_pt: float | None = Field(default=None, ge=9, le=42)
    align: HeadingAlign = "left"


class HeadingStylesOptions(BaseModel):
    # 默认对齐正式标书：章=黑体4号居中；节/条=黑体小4号居左
    h1: HeadingStyleOptions = Field(
        default_factory=lambda: HeadingStyleOptions(font_cn="黑体", size_pt=14, align="center")
    )
    h2: HeadingStyleOptions = Field(
        default_factory=lambda: HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left")
    )
    h3: HeadingStyleOptions = Field(
        default_factory=lambda: HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left")
    )


class TableStyleOptions(BaseModel):
    """Markdown 表导出样式。"""

    outer_border_pt: float = Field(default=0.5, ge=0.25, le=3.0)
    inner_border_pt: float = Field(default=0.5, ge=0.25, le=3.0)
    header_fill: str | None = Field(default=None, max_length=6)
    odd_row_fill: str | None = Field(default=None, max_length=6)
    even_row_fill: str | None = Field(default=None, max_length=6)

    @field_validator("header_fill", "odd_row_fill", "even_row_fill", mode="before")
    @classmethod
    def _normalize_hex(cls, value: object) -> str | None:
        if value is None or value == "":
            return None
        text = str(value).strip().lstrip("#").upper()
        if len(text) != 6 or any(c not in "0123456789ABCDEF" for c in text):
            raise ValueError("颜色须为 6 位十六进制")
        return text


class ExportOptions(BaseModel):
    """写入 DOCX 的排版选项；由预设灌默认值，可被高级项覆盖。"""

    profile: ExportProfile = ExportProfile.NORMAL
    paper_size: PaperSize = "a4"
    font_cn: FontCn = "宋体"
    font_en: str = Field(default="Times New Roman", max_length=64)
    body_font_size_pt: float = Field(default=12, ge=9, le=42)
    # 正文多倍行距；正式标书默认 1.25
    line_height: float = Field(default=1.25, ge=1.0, le=3.0)
    # 兼容旧字段：单边距；resolve 时展开为四边
    margin_mm: float | None = Field(default=None, ge=10, le=40)
    margin_top_mm: float = Field(default=25, ge=10, le=40)
    margin_bottom_mm: float = Field(default=25, ge=10, le=40)
    margin_left_mm: float = Field(default=25, ge=10, le=40)
    margin_right_mm: float = Field(default=25, ge=10, le=40)
    header_distance_mm: float = Field(default=20, ge=10, le=40)
    footer_distance_mm: float = Field(default=20, ge=10, le=40)
    page_numbers: bool = True
    page_number_align: PageAlign = "center"
    page_number_format: PageFormat = "numeric"
    # 兼容旧客户端：true 表示 Word TOC 域；新客户端优先使用 toc_mode。
    include_static_toc: bool = True
    # none：不生成；visible_outline：无页码目录快照；word_field：可更新 TOC 域。
    toc_mode: TocMode | None = None
    toc_max_level: int = Field(default=3, ge=1, le=4)
    toc_leader: TocLeader = "dots"
    header_text: str | None = Field(default=None, max_length=200)
    # 后置：页眉背景图 key（本期引擎忽略）
    header_background_key: str | None = Field(default=None, max_length=64)
    blind_mode: bool = False
    heading_styles: HeadingStylesOptions = Field(default_factory=HeadingStylesOptions)
    table_style: TableStyleOptions = Field(default_factory=TableStyleOptions)
    include_score_index: bool = True
    # 一级章另起 Word 节，页眉用章标题
    chapter_section_break: bool = True
    cover_enabled: bool = False
    # 后置：图片画框（本期引擎忽略）
    image_frame_enabled: bool = False
    # 按平台 level=1 章各出一本 DOCX；开启时关闭评分索引与按章分节。
    split_by_l1: bool = False
    # 分册下载文件名标签（单册 L1 标题）；仅分册写入 options_json
    split_chapter_title: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _expand_legacy_margin(self) -> "ExportOptions":
        if self.margin_mm is not None:
            # 旧 prefs 只带 margin_mm 时四边对齐
            m = self.margin_mm
            object.__setattr__(self, "margin_top_mm", m)
            object.__setattr__(self, "margin_bottom_mm", m)
            object.__setattr__(self, "margin_left_mm", m)
            object.__setattr__(self, "margin_right_mm", m)
        return self


class ExportStartRequest(BaseModel):
    """启动导出。options 优先；blind_mode 保留兼容旧前端。"""

    blind_mode: bool = False
    options: ExportOptions | None = None
    # 为 true 时把本次 options 写入项目导出偏好
    save_as_prefs: bool = False
    # 预检发现失效图片时须显式确认，才允许以占位符继续导出
    allow_image_placeholder: bool = False
    # 质检存在 error 级问题时须显式确认，才允许继续导出（会写审计）
    acknowledge_qc_errors: bool = False


class ExportStartResponse(BaseModel):
    job_id: str
    # 兼容：单文件或分册时的第一本
    export_id: str
    # 本次创建的全部导出记录（分册时多本）
    export_ids: list[str] = Field(default_factory=list)


class ExportPublic(BaseModel):
    id: str
    project_id: str
    status: str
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


class ExportImageIssue(BaseModel):
    """导出预检：章节内失效/缺失的图库图片。"""

    chapter_id: str
    chapter_title: str
    image_id: str | None = None
    url: str
    reason: str = Field(description="missing | file_missing | inaccessible")


class ExportPreflightPublic(BaseModel):
    checks: list[ExportCheckItem]
    blind_hits: list[str] = Field(default_factory=list)
    can_export: bool = True
    image_issues: list[ExportImageIssue] = Field(default_factory=list)
    # 全文质检 error 级问题数；>0 时导出须 acknowledge_qc_errors
    qc_error_count: int = 0
    qc_warning_count: int = 0
