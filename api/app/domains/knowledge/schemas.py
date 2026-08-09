"""知识库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.domains.knowledge.enums import (
    KnowledgeEnrichStatus,
    KnowledgeRetrievalMode,
    OutlineNodeKnowledgeMode,
    ProjectKnowledgeMode,
    KnowledgeScope,
    KnowledgeStatus,
)


class KnowledgeItemPublic(BaseModel):
    id: str
    title: str
    status: KnowledgeStatus
    enrich_status: KnowledgeEnrichStatus = KnowledgeEnrichStatus.PENDING
    scope: KnowledgeScope = KnowledgeScope.USER
    category: str | None = None
    keywords: str | None = None
    summary: str | None = None
    size: int | None = None
    created_at: datetime
    file_ext: str | None = Field(default=None, description="扩展名，如 md/txt/pdf")


class KnowledgeContentPublic(BaseModel):
    id: str
    title: str
    content: str
    content_type: str = Field(description="markdown 或 plain")


class KnowledgeHitRef(BaseModel):
    """撰写命中的知识条目（仅 ID + 标题，不落全文）。"""

    id: str
    title: str


class KnowledgeEvidencePublic(BaseModel):
    """章节本次生成实际注入的知识片段证据。"""

    id: str
    chapter_id: str
    job_id: str | None = None
    chapter_version: int
    knowledge_item_id: str | None = None
    knowledge_title_snapshot: str
    chunk_id: str | None = None
    heading_path: str = ""
    retrieval_mode: KnowledgeRetrievalMode
    item_content_hash: str | None = None
    excerpt_text: str
    excerpt_hash: str
    prompt_order: int
    retriever_version: str
    knowledge_revision: str | None = None
    created_at: datetime
    # 资料内容 hash 与当前条目不一致时为 True（条目已重解析/修订）
    stale: bool = False


class KnowledgeEvidenceListPublic(BaseModel):
    items: list[KnowledgeEvidencePublic] = Field(default_factory=list)
    unused_reason: str | None = None
    chapter_version: int | None = None


class KnowledgeFacetCount(BaseModel):
    key: str
    count: int


class KnowledgeFacetsPublic(BaseModel):
    scopes: list[KnowledgeFacetCount]
    categories: list[KnowledgeFacetCount]


class KnowledgeReferencePublic(BaseModel):
    """项目/节点策略对知识资料的引用位置。"""

    kind: str
    project_id: str
    project_title: str
    node_id: str | None = None
    node_title: str | None = None


class KnowledgeReferenceListPublic(BaseModel):
    items: list[KnowledgeReferencePublic] = Field(default_factory=list)


class ProjectKnowledgePolicy(BaseModel):
    """项目默认知识引用策略。"""

    mode: ProjectKnowledgeMode = ProjectKnowledgeMode.AUTO
    knowledge_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_mode_ids(self) -> "ProjectKnowledgePolicy":
        ids = [x.strip() for x in self.knowledge_ids if x and str(x).strip()]
        self.knowledge_ids = ids
        if self.mode == ProjectKnowledgeMode.SELECTED:
            if not ids:
                raise ValueError("selected 模式至少选择一份知识资料")
        elif ids:
            raise ValueError(f"{self.mode.value} 模式不得携带 knowledge_ids")
        return self


class OutlineNodeKnowledgePolicy(BaseModel):
    """章节节点知识引用策略。"""

    mode: OutlineNodeKnowledgeMode = OutlineNodeKnowledgeMode.INHERIT
    knowledge_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_mode_ids(self) -> "OutlineNodeKnowledgePolicy":
        ids = [x.strip() for x in self.knowledge_ids if x and str(x).strip()]
        self.knowledge_ids = ids
        if self.mode == OutlineNodeKnowledgeMode.SELECTED:
            if not ids:
                raise ValueError("selected 模式至少选择一份知识资料")
        elif ids:
            raise ValueError(f"{self.mode.value} 模式不得携带 knowledge_ids")
        return self

