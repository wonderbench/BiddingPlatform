"""统一 API 响应结构。"""

from typing import Any

from pydantic import BaseModel


class ApiResponse(BaseModel):
    code: int = 0
    message: str = "ok"
    data: Any = None


def success(data: Any = None, message: str = "ok", code: int = 0) -> dict[str, Any]:
    return ApiResponse(code=code, message=message, data=data).model_dump()


def failure(message: str, code: int = 1, data: Any = None) -> dict[str, Any]:
    return ApiResponse(code=code, message=message, data=data).model_dump()
