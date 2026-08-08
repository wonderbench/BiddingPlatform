"""图片库 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field


class GalleryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class GalleryUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class GalleryPublic(BaseModel):
    id: str
    name: str
    scope: str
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
    created_at: datetime
