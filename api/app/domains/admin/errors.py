"""管理端错误码。"""

from app.core.errors import AppError


class AdminUsernameExistsError(AppError):
    def __init__(self) -> None:
        super().__init__(message="用户名已存在", code=40910, http_status=409)


class AdminCannotDisableSelfError(AppError):
    def __init__(self) -> None:
        super().__init__(message="不能禁用当前登录账号", code=40311, http_status=403)
