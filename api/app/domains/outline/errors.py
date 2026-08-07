"""目录域错误。"""

from app.core.errors import AppError


class OutlineNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="方案目录不存在", code=40451, http_status=404)


class OutlineGenerateError(AppError):
    def __init__(self, message: str = "无法启动目录生成") -> None:
        super().__init__(message=message, code=40051, http_status=400)


class OutlineDirectionNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="编写方向不存在", code=40452, http_status=404)


class OutlinePreviewInvalidError(AppError):
    def __init__(self, message: str = "章目录预览无效或为空") -> None:
        super().__init__(message=message, code=40052, http_status=400)
