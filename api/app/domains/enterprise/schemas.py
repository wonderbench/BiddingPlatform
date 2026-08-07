"""企业信息 DTO。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EnterpriseProfilePublic(BaseModel):
    basic_json: dict[str, Any]
    certificates_json: list[Any]
    personnel_json: list[Any]
    performance_json: list[Any]
    finance_json: list[Any]
    updated_at: datetime | None = None


class EnterpriseProfileUpdateRequest(BaseModel):
    basic_json: dict[str, Any] | None = None
    certificates_json: list[Any] | None = None
    personnel_json: list[Any] | None = None
    performance_json: list[Any] | None = None
    finance_json: list[Any] | None = None


class EnterpriseAssetPublic(BaseModel):
    url: str
    path: str


class EnterpriseAssetUploadRequest(BaseModel):
    field: str = Field(default="logo", max_length=64)
