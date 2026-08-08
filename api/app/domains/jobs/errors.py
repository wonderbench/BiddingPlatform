"""Job 域错误。"""

from app.core.errors import AppError


class JobNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="任务不存在", code=40410, http_status=404)


class JobCancelError(AppError):
    def __init__(self, message: str = "任务无法取消") -> None:
        super().__init__(message=message, code=40011, http_status=400)
