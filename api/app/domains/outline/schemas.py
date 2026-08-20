"""目录 DTO。"""

from typing import Any, Literal

from pydantic import BaseModel, Field


class OutlineGenerateRequest(BaseModel):
    model_ref: str | None = Field(default=None, max_length=80)


class OutlinePipelineRequest(BaseModel):
    """Step3 一键流水线：方向 → 目录 → 可选智能篇幅。"""

    model_ref: str | None = Field(default=None, max_length=80)
    include_alloc: bool = False


class OutlineGenerateResponse(BaseModel):
    job_id: str


class OutlineAiExpandRequest(BaseModel):
    mode: Literal["add_child", "add_sibling"]
    node_id: str
    user_require: str = ""
    catalog_style: str | None = None
    max_depth: int = Field(default=2, ge=1, le=5)  # 相对生成子树深度
    count: int = Field(default=3, ge=1, le=20)
    model_ref: str | None = None


class OutlineAiOptimizeRequest(BaseModel):
    node_id: str
    user_require: str = Field(..., min_length=1, max_length=5000)
    catalog_style: str | None = None
    model_ref: str | None = None


class OutlineAiDiffRequest(BaseModel):
    node_id: str | None = None  # None = 一键差异化 all L1
    user_require: str = ""
    catalog_style: str | None = None
    start_level: int | None = Field(default=None, ge=1, le=6)  # 自此级起差异化
    model_ref: str | None = None


class OutlineNodeInput(BaseModel):
    id: str | None = Field(default=None, max_length=36)
    parent_id: str | None = Field(default=None, max_length=36)
    title: str = Field(..., min_length=1, max_length=512)
    level: int = Field(default=1, ge=1, le=6)
    target_words: int = Field(default=0, ge=0, le=3600)
    sort: int = Field(default=0, ge=0)
    score_refs: list[str] | None = None
    word_length_basis: str | None = Field(default=None, max_length=2000)
    write_meta: dict[str, Any] | None = None


class OutlineNodePublic(BaseModel):
    id: str
    parent_id: str | None
    title: str
    level: int
    target_words: int
    sort: int
    # L1 与 OutlineDirection.chapter_key 对齐；子节点可空
    chapter_key: str | None = None
    score_refs: list[str] | None = None
    word_length_basis: str | None = None
    write_meta: dict[str, Any] | None = None
    children: list["OutlineNodePublic"] = Field(default_factory=list)


class OutlineTreePublic(BaseModel):
    project_id: str
    nodes: list[OutlineNodePublic]
    confirmed: bool = False
    revision: int = 1


class OutlineReplaceRequest(BaseModel):
    nodes: list[OutlineNodeInput] = Field(default_factory=list)
    confirmed: bool | None = None
    expected_revision: int = Field(..., ge=1)


class OutlineConfirmRequest(BaseModel):
    """进正文前确认：写入篇幅档并推进步骤。"""

    word_length_mode: Literal["fixed", "smart"] = "fixed"
    # fixed 时必填（前端档位）；smart 时可空
    segment_word_count: int | None = Field(default=None, ge=0, le=20000)


class OutlineConfirmResponse(BaseModel):
    """fixed：同步返回树；smart：仅返回 job_id，步骤仍为 outline。"""

    project_id: str
    confirmed: bool
    job_id: str | None = None
    nodes: list[OutlineNodePublic] | None = None


class OutlineDirectionPublic(BaseModel):
    id: str
    sort: int
    title: str
    content_md: str
    catalog_style: str | None = None
    catalog_level: int | None = None
    extra_require: str | None = None
    preview_json: str | None = None
    # 与 L1 OutlineNode 稳定绑定；生成时分配
    chapter_key: str | None = None


class OutlineDirectionListPublic(BaseModel):
    project_id: str
    items: list[OutlineDirectionPublic] = Field(default_factory=list)


class OutlineDirectionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    content_md: str | None = Field(default=None, max_length=50_000)
    sort: int | None = Field(default=None, ge=0)
    catalog_style: str | None = Field(default=None, max_length=32)
    catalog_level: int | None = Field(default=None, ge=3, le=7)
    extra_require: str | None = Field(default=None, max_length=10_000)


class OutlineDirectionRegenerateRequest(BaseModel):
    model_ref: str | None = Field(default=None, max_length=80)


class OutlineDirectionPreviewRequest(BaseModel):
    catalog_style: str | None = Field(default=None, max_length=32)
    catalog_level: int | None = Field(default=None, ge=3, le=7)
    extra_require: str | None = Field(default=None, max_length=10_000)
    model_ref: str | None = Field(default=None, max_length=80)


class OutlineDirectionApplyPreviewRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    content_md: str | None = Field(default=None, max_length=50_000)
    catalog_style: str | None = Field(default=None, max_length=32)
    catalog_level: int | None = Field(default=None, ge=3, le=7)
    extra_require: str | None = Field(default=None, max_length=10_000)


class OutlineDirectionApplyPreviewResponse(BaseModel):
    direction: OutlineDirectionPublic
    outline: OutlineTreePublic


OutlineNodePublic.model_rebuild()
