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
    # 工作模型档：当前均映射 deepseek-v4-flash
    model_tier: ParseModelTier = ParseModelTier.FLAGSHIP


class ParseReExtractRequest(BaseModel):
    """重抽结构。默认 light（零成本）；quality 额外整理概况。

    refresh_scores=true 时不保留旧评分，并按 quality 档重跑评分多段抽取。
    """

    quality_tier: ParseQualityTier = ParseQualityTier.LIGHT
    model_tier: ParseModelTier = ParseModelTier.FLAGSHIP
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
    markdown_path: str | None = None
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


class ParseConfirmRequest(BaseModel):
    """确认解析并进入规划。评分为空时须 acknowledge_empty_scores=true。"""

    acknowledge_empty_scores: bool = False
