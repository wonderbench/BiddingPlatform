"""目录 DTO。"""

from pydantic import BaseModel, Field


class OutlineGenerateRequest(BaseModel):
    model_ref: str | None = Field(default=None, max_length=80)


class OutlineGenerateResponse(BaseModel):
    job_id: str


class OutlineNodeInput(BaseModel):
    id: str | None = Field(default=None, max_length=36)
    parent_id: str | None = Field(default=None, max_length=36)
    title: str = Field(..., min_length=1, max_length=512)
    level: int = Field(default=1, ge=1, le=6)
    target_words: int = Field(default=0, ge=0)
    sort: int = Field(default=0, ge=0)
    score_refs: list[str] | None = None


class OutlineNodePublic(BaseModel):
    id: str
    parent_id: str | None
    title: str
    level: int
    target_words: int
    sort: int
    score_refs: list[str] | None = None
    children: list["OutlineNodePublic"] = Field(default_factory=list)


class OutlineTreePublic(BaseModel):
    project_id: str
    nodes: list[OutlineNodePublic]
    confirmed: bool = False


class OutlineReplaceRequest(BaseModel):
    nodes: list[OutlineNodeInput] = Field(default_factory=list)
    confirmed: bool | None = None


class OutlineDirectionPublic(BaseModel):
    id: str
    sort: int
    title: str
    content_md: str


class OutlineDirectionListPublic(BaseModel):
    project_id: str
    items: list[OutlineDirectionPublic] = Field(default_factory=list)


class OutlineDirectionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    content_md: str = Field(default="", max_length=50_000)


OutlineNodePublic.model_rebuild()
