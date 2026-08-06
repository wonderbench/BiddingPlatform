"""解析域错误。"""

from app.core.errors import AppError


class ParseResultNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="解析结果不存在", code=40430, http_status=404)


class ParseStartError(AppError):
    def __init__(self, message: str = "无法启动解析") -> None:
        super().__init__(message=message, code=40040, http_status=400)
