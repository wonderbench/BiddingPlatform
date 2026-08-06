"""规划域错误。"""

from app.core.errors import AppError


class PlanNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="写作规划不存在", code=40450, http_status=404)


class PlanGenerateError(AppError):
    def __init__(self, message: str = "无法启动规划生成") -> None:
        super().__init__(message=message, code=40050, http_status=400)
