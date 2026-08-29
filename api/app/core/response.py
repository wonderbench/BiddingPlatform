"""统一 API 响应结构。"""

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """主路径端点用 response_model=ApiResponse[DTO] 绑定 OpenAPI 响应形状。"""

    code: int = 0
    message: str = "ok"
    data: T | None = None


def success(data: Any = None, message: str = "ok", code: int = 0) -> dict[str, Any]:
    return ApiResponse(code=code, message=message, data=data).model_dump()


def failure(message: str, code: int = 1, data: Any = None) -> dict[str, Any]:
    return ApiResponse(code=code, message=message, data=data).model_dump()
