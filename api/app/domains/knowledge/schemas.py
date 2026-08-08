"""知识库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.domains.knowledge.enums import KnowledgeScope, KnowledgeStatus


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
