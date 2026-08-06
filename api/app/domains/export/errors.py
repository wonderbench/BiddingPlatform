"""导出域错误。"""

from app.core.errors import AppError


class ExportNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="导出记录不存在", code=40471, http_status=404)


class ExportBlockedError(AppError):
    def __init__(self, message: str = "暂无可导出的正文内容") -> None:
        super().__init__(message=message, code=40071, http_status=400)


class ExportNotReadyError(AppError):
    def __init__(self, message: str = "导出尚未完成") -> None:
        super().__init__(message=message, code=40072, http_status=400)
