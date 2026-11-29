"""图片库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domains.images.enums import DiagramStatus, GalleryScope
from app.domains.images.metadata import normalize_tags, validate_tags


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
    description: str | None
    tags: list[str]
    # 当前用户可访问项目中引用该图的章节数
    usage_count: int
    content_version: int
    created_at: datetime
    updated_at: datetime


class GalleryImageListPublic(BaseModel):
    items: list[GalleryImagePublic]
    total: int


class GalleryImageUpdateRequest(BaseModel):
    """仅处理请求中出现的字段；description / category 传 null 或空串表示清空。"""

    name: str | None = Field(default=None, min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=64)
    tags: list[str] | None = Field(default=None, max_length=50)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip()
        if not clean:
            raise ValueError("图片名称不能为空")
        return clean

    @field_validator("tags")
    @classmethod
    def validate_tags_field(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else validate_tags(normalize_tags(value))


class GalleryImageBatchTagsRequest(BaseModel):
    image_ids: list[str] = Field(min_length=1, max_length=100)
    add_tags: list[str] = Field(default_factory=list, max_length=50)
    remove_tags: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("add_tags", "remove_tags")
    @classmethod
    def validate_tags_field(cls, value: list[str]) -> list[str]:
        return validate_tags(normalize_tags(value))

    @model_validator(mode="after")
    def require_change(self) -> "GalleryImageBatchTagsRequest":
        if not self.add_tags and not self.remove_tags:
            raise ValueError("请至少填写一个要添加或移除的标签")
        return self


class ImageTagFacet(BaseModel):
    tag: str
    count: int


class ImageFacetsPublic(BaseModel):
    """可访问图库内的标签与分类候选，供筛选器使用。"""

    tags: list[ImageTagFacet]
    categories: list[str]


class ImageReferencePublic(BaseModel):
    """章节对图库图片的引用位置。"""

    image_id: str
    chapter_id: str
    project_id: str
    project_title: str
    chapter_title: str
    # 从一级章节到当前章节的目录节点标题路径
    outline_path: list[str] = Field(default_factory=list)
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
