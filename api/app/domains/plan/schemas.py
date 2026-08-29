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
    expected_revision: int = Field(..., ge=1)
    # 失败草稿并发：与 PlanPublic.draft_revision 对齐
    expected_draft_revision: int | None = Field(default=None, ge=1)
    # 下一步进目录前的轻量配置（写入 meta_json，供 Step3 消费）
    catalog_style: str | None = Field(default=None, max_length=32)
    catalog_level: int | None = Field(default=None, ge=3, le=7)
    # 分章目标深度：键为章序（"0","1",…），值为 3–7；与 catalog_chapters 下标对齐
    chapter_depths: dict[str, int] | None = None
    # 分章标题（评分项/目录依据），勿用规划稿文档大标题
    catalog_chapters: list[str] | None = None


class PlanConfirmRequest(BaseModel):
    # 结构校验失败时须显式覆盖，写入审计
    acknowledge_plan_override: bool = False


class PlanPublic(BaseModel):
    project_id: str
    content_md: str
    model_ref: str | None
    confirmed: bool
    revision: int = 1
    updated_at: datetime | None
    # 来自 meta_json：生成中 / 是否触达篇幅上限
    generating: bool = False
    truncated: bool = False
    catalog_style: str | None = None
    catalog_level: int | None = None
    chapter_depths: dict[str, int] | None = None
    catalog_chapters: list[str] | None = None
    # 进正文前预设篇幅（meta_json）
    word_length_mode: str | None = None
    segment_word_count: int | None = None
    # 生成失败说明；content_md 仅为正式稿，草稿见 draft_preview
    failed: bool = False
    fail_reason: str | None = None
    unpublished_draft: bool = False
    draft_preview: str | None = None
    draft_content_hash: str | None = None
    draft_revision: int | None = None
