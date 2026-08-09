"""应用级异常与全局处理器。"""

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.response import failure

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        message: str,
        code: int = 40000,
        http_status: int = 400,
        data: object | None = None,
    ) -> None:
        self.message = message
        self.code = code
        self.http_status = http_status
        # 可选结构化附加信息（如 IMAGE_IN_USE 引用位置），默认不出现在 envelope
        self.data = data
        super().__init__(message)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content=failure(
                message=exc.message,
                code=exc.code,
                data=jsonable_encoder(exc.data) if exc.data is not None else None,
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=failure(message=str(exc.detail), code=exc.status_code),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Pydantic value_error 的 ctx.error 可能是 Exception 实例，须可 JSON 序列化
        return JSONResponse(
            status_code=422,
            content=failure(
                message="请求参数校验失败",
                code=42200,
                data=jsonable_encoder(exc.errors(), custom_encoder={Exception: str}),
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("未处理异常 path=%s", request.url.path)
        return JSONResponse(
            status_code=500,
            content=failure(message="服务内部错误", code=50000),
        )
