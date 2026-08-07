"""知识库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class KnowledgeItemPublic(BaseModel):
    id: str
    title: str
    status: str
    scope: str = "user"
    keywords: str | None = None
    summary: str | None = None
    size: int | None = None
    created_at: datetime
    file_ext: str | None = Field(default=None, description="扩展名，如 md/txt/pdf")
