"""管理端错误码。"""

from app.core.errors import AppError


class AdminUsernameExistsError(AppError):
    def __init__(self) -> None:
        super().__init__(message="用户名已存在", code=40910, http_status=409)


class AdminCannotDisableSelfError(AppError):
    def __init__(self) -> None:
        super().__init__(message="不能禁用当前登录账号", code=40311, http_status=403)


class AdminLastAdminError(AppError):
    def __init__(self) -> None:
        super().__init__(
            message="不能禁用或降级最后一名启用中的管理员",
            code=40312,
            http_status=403,
        )


class AdminUserNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="用户不存在", code=40411, http_status=404)


class AdminJobNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="任务不存在", code=40440, http_status=404)


class AdminJobActionError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(message=message, code=40041, http_status=400)
