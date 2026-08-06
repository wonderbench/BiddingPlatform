"""鉴权请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class RegisterRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11)
    password: str = Field(..., min_length=8, max_length=72)
    nickname: str | None = Field(default=None, max_length=64)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if not value.isdigit() or not value.startswith("1"):
            raise ValueError("手机号格式不正确")
        return value


class LoginRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11)
    password: str = Field(..., min_length=8, max_length=72)


class TokenData(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserPublic(BaseModel):
    id: str
    phone: str
    nickname: str | None
    created_at: datetime


class UserUpdateRequest(BaseModel):
    nickname: str | None = Field(default=None, max_length=64)
