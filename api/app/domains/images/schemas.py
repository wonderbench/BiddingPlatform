"""图片库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.domains.images.enums import DiagramStatus, GalleryScope


class GalleryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class GalleryUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class GalleryPublic(BaseModel):
    id: str
    user_id: str | None
    name: str
    scope: GalleryScope
    owner_nickname: str | None
    created_at: datetime
    updated_at: datetime


class GalleryImagePublic(BaseModel):
    id: str
    gallery_id: str
    name: str
    url: str
    size: int
    status: str
    category: str | None
    content_version: int
    created_at: datetime
    updated_at: datetime


class ImageReferencePublic(BaseModel):
    """章节对图库图片的引用位置。"""

    image_id: str
    chapter_id: str
    project_id: str
    project_title: str
    chapter_title: str
    alt: str | None = None
    created_at: datetime


class ImageReferenceListPublic(BaseModel):
    items: list[ImageReferencePublic] = Field(default_factory=list)


class DiagramCreateRequest(BaseModel):
    name: str = Field(default="未命名流程图", min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("流程图名称不能为空")
        return clean


class DiagramRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("流程图名称不能为空")
        return clean


class DiagramSourceSaveRequest(BaseModel):
    # 上限由域校验返回 40088；这里只把契约约束写入 OpenAPI，避免 Pydantic 提前改成 422。
    source: str = Field(json_schema_extra={"maxLength": 50_000})
    expected_version: int = Field(ge=0)


class DiagramProjectListItem(BaseModel):
    id: str
    name: str
    status: DiagramStatus
    source_version: int
    publish_version: int
    published_source_version: int | None
    published_image_id: str | None
    published_gallery_id: str | None
    thumbnail_url: str | None
    created_at: datetime
    updated_at: datetime


class DiagramProjectDetail(DiagramProjectListItem):
    source: str
    source_sha256: str | None
    user_id: str


class DiagramSourceSaveResult(BaseModel):
    source_version: int
    source_sha256: str | None
    status: DiagramStatus
    updated_at: datetime


class DiagramProjectListPublic(BaseModel):
    items: list[DiagramProjectListItem] = Field(default_factory=list)
    total: int


class DiagramPublishResult(BaseModel):
    image: GalleryImagePublic
    project: DiagramProjectListItem
