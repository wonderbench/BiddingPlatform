"""Job 域错误。"""

from app.core.errors import AppError


class JobNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="任务不存在", code=40410, http_status=404)
