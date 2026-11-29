"""章节 DTO。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.domains.chapters.enums import ChapterStatus
from app.domains.knowledge.schemas import KnowledgeHitRef


class ChapterEditingBy(BaseModel):
    """正在编辑本章的其他用户（软租约，仅提示）。"""

    user_id: str
    username: str
    since: datetime


class ChapterEditLeasePublic(BaseModel):
    chapter_id: str
    # 当前请求者是否持有租约（释放后为 False）
    held_by_me: bool
    # 他人持有未过期租约时给出；此时本次不会抢占，也不阻断编辑
    held_by_other: ChapterEditingBy | None = None
    ttl_seconds: int


class ChapterPublic(BaseModel):
    id: str
    project_id: str
    outline_node_id: str
    title: str
    content_md: str
    # 正文字符数（去空白口径与前端 countContentChars 一致）；summary 列表可只带此字段
    content_chars: int = 0
    status: ChapterStatus
    model_used: str | None = None
    knowledge_hits: list[KnowledgeHitRef] = Field(default_factory=list)
    version: int
    content_stale: bool = False
    locked_from_proposal: bool = False
    updated_at: datetime
    # 他人正在编辑（列表/详情填充；保存类响应为空）
    editing_by: ChapterEditingBy | None = None


class ChapterListPublic(BaseModel):
    project_id: str
    chapters: list[ChapterPublic]
    # True：本次为进度摘要（content_md 可能为空，以 content_chars/status 为准）
    summary: bool = False


class ChapterPatchRequest(BaseModel):
    content_md: str | None = None
    status: ChapterStatus | None = None
    # 乐观锁：必须与当前 version 一致，否则 409
    expected_version: int = Field(..., ge=1)


class ChapterBatchPatchItem(ChapterPatchRequest):
    chapter_id: str = Field(..., min_length=1, max_length=36)


class ChapterBatchPatchRequest(BaseModel):
    changes: list[ChapterBatchPatchItem] = Field(..., min_length=1, max_length=100)


class ChapterBatchPatchPublic(BaseModel):
    chapters: list[ChapterPublic]


class ChapterWriteRequest(BaseModel):
    node_ids: list[str] | None = Field(default=None, description="不传则编写全部叶子章节")
    # True：覆盖已有正文（底栏「重新生成」）；默认仍跳过 draft/done
    force: bool = False
    model_ref: str | None = Field(default=None, max_length=128)


class ChapterRewriteRequest(BaseModel):
    model_ref: str | None = Field(default=None, max_length=128)
    requirements: str | None = Field(
        default=None,
        max_length=2000,
        description="仅本次重写生效的临时要求",
    )


class ChapterStaleRewritePublic(BaseModel):
    """批量重写因项目事实变更而过期（content_stale）的章节。"""

    job_ids: list[str]
    chapter_ids: list[str]
    skipped: list[str] = Field(default_factory=list, description="未能入队的章节（含原因）")


class ChapterJobResponse(BaseModel):
    job_id: str


class WriteAssistRequest(BaseModel):
    outline_node_id: str = Field(..., min_length=1, max_length=36)
    field: Literal["direction", "require"]
    hint: str | None = Field(default=None, max_length=500)


class WriteAssistResponse(BaseModel):
    text: str


class TextTransformRequest(BaseModel):
    outline_node_id: str = Field(..., min_length=1, max_length=36)
    action: Literal["expand", "shrink", "rewrite", "summarize_table"]
    selected_text: str = Field(..., min_length=1, max_length=6000)
    hint: str | None = Field(default=None, max_length=500)


class TextTransformResponse(BaseModel):
    text: str


class ImageKeywordsRequest(BaseModel):
    outline_node_id: str = Field(..., min_length=1, max_length=36)
    content_excerpt: str | None = Field(default=None, max_length=4000)


class ImageKeywordsResponse(BaseModel):
    keywords: list[str] = Field(default_factory=list)


class TerminologyCheckRequest(BaseModel):
    chapter_id: str | None = Field(default=None, min_length=1, max_length=36)


class TerminologyFindingPublic(BaseModel):
    rule_id: str
    term: str
    matched_text: str
    confidence: str
    chapter_id: str
    outline_node_id: str
    chapter_title: str
    chapter_version: int
    line: int
    start_offset: int
    end_offset: int
    excerpt: str
    suggestion: str


class TerminologyCheckPublic(BaseModel):
    project_id: str
    applicable: bool
    enabled: bool = Field(description="生产术语规则包是否已发布")
    pack_id: str
    pack_version: str
    scanned_chapter_count: int
    scanned_chars: int
    hit_count: int
    items: list[TerminologyFindingPublic] = Field(default_factory=list)


class ProposalPreviewRequest(BaseModel):
    content_md: str = Field(..., min_length=1, max_length=2_000_000)


class ProposalSectionPublic(BaseModel):
    index: int
    title: str
    level: int
    body_chars: int


class ProposalLeafMappingPublic(BaseModel):
    outline_node_id: str
    chapter_id: str
    chapter_version: int
    title: str
    status: Literal["matched", "conflict", "unmatched_leaf"]
    section_index: int | None = None
    section_title: str | None = None
    confidence: float | None = None
    match_kind: Literal["exact", "normalized", "fuzzy"] | None = None
    existing_chars: int = 0
    locked_from_proposal: bool = False


class ProposalPreviewPublic(BaseModel):
    sections: list[ProposalSectionPublic] = Field(default_factory=list)
    leaves: list[ProposalLeafMappingPublic] = Field(default_factory=list)
    unmatched_sections: list[ProposalSectionPublic] = Field(default_factory=list)


class ProposalMappingItem(BaseModel):
    outline_node_id: str = Field(..., min_length=1, max_length=36)
    section_index: int = Field(..., ge=0)
    expected_version: int = Field(..., ge=1)
    on_conflict: Literal["overwrite", "keep"] = "keep"


class ProposalImportRequest(BaseModel):
    """确认映射后写入；items 缺省时按自动匹配结果写入且冲突一律保留原文。"""

    content_md: str = Field(..., min_length=1, max_length=2_000_000)
    items: list[ProposalMappingItem] | None = None


class ProposalImportPublic(BaseModel):
    matched: int
    unmatched: list[str] = Field(default_factory=list)
    chapter_ids: list[str] = Field(default_factory=list)
    skipped_conflicts: list[str] = Field(default_factory=list)
    pending_added: int = 0


class ProposalPendingPublic(BaseModel):
    id: str
    title: str
    level: int
    content_md: str
    created_at: datetime


class ProposalPendingListPublic(BaseModel):
    items: list[ProposalPendingPublic] = Field(default_factory=list)


class ProposalPendingAttachRequest(BaseModel):
    outline_node_id: str = Field(..., min_length=1, max_length=36)
    expected_version: int = Field(..., ge=1)
    mode: Literal["replace", "append"] = "replace"


class ChapterQcFindingPublic(BaseModel):
    rule_id: str
    severity: Literal["error", "warning", "info"]
    message: str
    evidence: str | None = None
    fingerprint: str


class ChapterQcPublic(BaseModel):
    chapter_id: str
    chapter_title: str | None = None
    finding_count: int
    findings: list[ChapterQcFindingPublic] = Field(default_factory=list)


class ProjectQcPublic(BaseModel):
    """全文质检：仅含有正文的章节。"""

    chapter_count: int
    total_findings: int
    error_count: int
    warning_count: int
    info_count: int
    chapters: list[ChapterQcPublic] = Field(default_factory=list)
