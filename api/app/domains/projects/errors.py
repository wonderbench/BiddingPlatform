"""项目域错误。"""

from app.core.errors import AppError


class ProjectNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="项目不存在", code=40401, http_status=404)


class ProjectDeleteForbiddenError(AppError):
    def __init__(self) -> None:
        super().__init__(message="仅管理员可删除项目", code=40311, http_status=403)


class ProjectRollbackError(AppError):
    def __init__(self, message: str = "无法回退到目标步骤") -> None:
        super().__init__(message=message, code=40920, http_status=409)
