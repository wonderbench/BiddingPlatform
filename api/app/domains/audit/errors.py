"""标书审核域错误。"""

from app.core.errors import AppError


class AuditProjectNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="质检项目不存在", code=40490, http_status=404)


class AuditUploadError(AppError):
    def __init__(self, message: str = "文件上传失败") -> None:
        super().__init__(message=message, code=40090, http_status=400)


class AuditStateError(AppError):
    def __init__(self, message: str = "当前状态不允许该操作") -> None:
        super().__init__(message=message, code=40990, http_status=409)
