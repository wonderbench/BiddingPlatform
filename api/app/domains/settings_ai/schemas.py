"""AI 设置请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.domains.settings_ai.enums import ProviderProtocol


class ProviderModelPublic(BaseModel):
    id: str
    model_id: str
    display_name: str
    enabled: bool


class ProviderPublic(BaseModel):
    id: str
    name: str
    protocol: str
    base_url: str
    api_key_hint: str
    enabled: bool
    models: list[ProviderModelPublic]
    created_at: datetime
    updated_at: datetime


class ProviderCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    protocol: ProviderProtocol
    base_url: str = Field(..., min_length=1, max_length=512)
    api_key: str = Field(..., min_length=1, max_length=512)
    enabled: bool = True


class ProviderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    protocol: ProviderProtocol | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    api_key: str | None = Field(default=None, min_length=1, max_length=512)
    enabled: bool | None = None


class ProviderModelCreateRequest(BaseModel):
    model_id: str = Field(..., min_length=1, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=128)
    enabled: bool = True


class ProviderModelUpdateRequest(BaseModel):
    model_id: str | None = Field(default=None, min_length=1, max_length=128)
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    enabled: bool | None = None


class AiDefaultsPublic(BaseModel):
    plan_model: str | None
    write_model: str | None
    rewrite_model: str | None


class AiDefaultsUpdateRequest(BaseModel):
    plan_model: str | None = Field(default=None, max_length=80)
    write_model: str | None = Field(default=None, max_length=80)
    rewrite_model: str | None = Field(default=None, max_length=80)


class MineruSettingsPublic(BaseModel):
    token_hint: str
    model_version: str


class MineruWorkerPublic(BaseModel):
    configured: bool


class ProviderWorkerPublic(BaseModel):
    id: str
    name: str
    protocol: str
    base_url: str
    enabled: bool
    models: list[ProviderModelPublic]
    created_at: datetime
    updated_at: datetime


class MineruSettingsUpdateRequest(BaseModel):
    token: str | None = Field(default=None, min_length=1, max_length=512)
    model_version: str | None = Field(default=None, min_length=1, max_length=32)


class MineruTestRequest(BaseModel):
    token: str | None = Field(default=None, min_length=1, max_length=512)


class ConnectionTestResult(BaseModel):
    ok: bool
    message: str
    latency_ms: int | None = None
