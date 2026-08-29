"""解析 DTO。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.domains.parse.enums import ParseMode, ParseModelTier, ParseQualityTier


class ParseStartRequest(BaseModel):
    mode: ParseMode
    source_file_id: str | None = None
    # light：仅启发式（目录/清单）；quality：概况 LLM + 评分 LLM
    quality_tier: ParseQualityTier = ParseQualityTier.QUALITY
    # 默认标准档（flash），与 AGENTS.md 付费节流一致；旗舰需显式选择
    model_tier: ParseModelTier = ParseModelTier.STANDARD


class ParseReExtractRequest(BaseModel):
    """重抽结构。默认 light（零成本）；quality 额外整理概况。

    refresh_scores=true 时不保留旧评分，并按 quality 档重跑评分多段抽取。
    """

    quality_tier: ParseQualityTier = ParseQualityTier.LIGHT
    model_tier: ParseModelTier = ParseModelTier.STANDARD
    refresh_scores: bool = False


class ParseStartResponse(BaseModel):
    job_id: str
    job_type: str
    parse_status: str


class ParseResultPublic(BaseModel):
    project_id: str
    overview: dict[str, Any] | list[Any] | str | None = None
    scores: list[Any] | dict[str, Any] | None = None
    veto: list[Any] | dict[str, Any] | None = None
    quality: dict[str, Any] | None = None
    boq: str | None = None
    boq_items: list[dict[str, Any]] | None = None
    revision: int = 1
    updated_at: datetime | None = None


class ParseResultPatchRequest(BaseModel):
    overview: dict[str, Any] | list[Any] | str | None = None
    scores: list[Any] | dict[str, Any] | None = None
    veto: list[Any] | dict[str, Any] | None = None
    quality: dict[str, Any] | None = None
    boq: str | None = None
    boq_items: list[dict[str, Any]] | None = None
    markdown_text: str | None = Field(
        default=None,
        description="手动补录 Markdown 正文；写入 FILES_ROOT 并更新 markdown_path",
    )
    expected_revision: int = Field(..., ge=1)
    # 解析确认后改选标段：须显式同意回退解析步并失效下游
    relock_lot: bool = False


class ParseMarkdownPublic(BaseModel):
    project_id: str
    content_md: str
    next_cursor: int | None = None
    total_chars: int


class ParseConfirmRequest(BaseModel):
    """确认解析并进入规划。评分为空/低置信否决项时须对应 acknowledge。"""

    acknowledge_empty_scores: bool = False
    acknowledge_low_confidence: bool = False


class FormatExistingTocRequest(BaseModel):
    """粘贴已有目录 → 智能提取（对齐小晓 F_FORMAT_MK_DIR）。"""

    text: str = Field(..., min_length=1, max_length=100_000)
    model_tier: ParseModelTier = ParseModelTier.STANDARD


class FormatExistingTocResponse(BaseModel):
    toc: list[str]
    markdown: str
    source: str
    model_id: str | None = None
    note: str | None = None
    model_resolve: dict[str, str] | None = None
