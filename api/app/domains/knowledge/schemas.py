"""知识库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.domains.knowledge.enums import (
    OutlineNodeKnowledgeMode,
    ProjectKnowledgeMode,
    KnowledgeScope,
    KnowledgeStatus,
)


class KnowledgeItemPublic(BaseModel):
    id: str
    title: str
    status: KnowledgeStatus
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


class KnowledgeFacetCount(BaseModel):
    key: str
    count: int


class KnowledgeFacetsPublic(BaseModel):
    scopes: list[KnowledgeFacetCount]
    categories: list[KnowledgeFacetCount]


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

