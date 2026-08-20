"""鉴权域错误码。"""

from app.core.errors import AppError


class RegisterClosedError(AppError):
    def __init__(self) -> None:
        super().__init__(message="不开放注册", code=41001, http_status=410)


class InvalidCredentialsError(AppError):
    def __init__(self) -> None:
        super().__init__(message="用户名或密码错误", code=40101, http_status=401)


class AccountDisabledError(AppError):
    def __init__(self) -> None:
        super().__init__(message="账号已禁用，请联系管理员", code=40103, http_status=401)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "未登录或令牌无效") -> None:
        super().__init__(message=message, code=40100, http_status=401)


class ForbiddenRoleError(AppError):
    def __init__(self) -> None:
        super().__init__(message="当前角色无权执行此操作", code=40310, http_status=403)


class ViewerWriteForbiddenError(AppError):
    def __init__(self) -> None:
        super().__init__(message="观察端账号禁止写入", code=40313, http_status=403)


class InvalidOldPasswordError(AppError):
    def __init__(self) -> None:
        super().__init__(message="原密码不正确", code=40102, http_status=401)


class MustChangePasswordError(AppError):
    def __init__(self) -> None:
        super().__init__(message="请先修改初始密码后再使用系统", code=40314, http_status=403)


class TooManyLoginAttemptsError(AppError):
    def __init__(self) -> None:
        super().__init__(message="登录失败次数过多，请稍后再试", code=42901, http_status=429)


class IntegrationTokenScopeError(AppError):
    def __init__(self) -> None:
        super().__init__(message="集成令牌缺少访问该资源的 scope", code=40315, http_status=403)


class IntegrationTokenInvalidScopeError(AppError):
    def __init__(self) -> None:
        super().__init__(message="集成令牌 scope 无效", code=40015, http_status=400)
