"""源文件 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class SourceFilePublic(BaseModel):
    id: str
    project_id: str
    kind: str
    original_name: str
    size: int
    sha256: str
    created_at: datetime


class SourceUploadMeta(BaseModel):
    kind: str = Field(description="original | md | attach")
