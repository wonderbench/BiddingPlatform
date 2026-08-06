"""鉴权域错误码。"""

from app.core.errors import AppError


class PhoneAlreadyRegisteredError(AppError):
    def __init__(self) -> None:
        super().__init__(message="手机号已注册", code=40901, http_status=409)


class InvalidCredentialsError(AppError):
    def __init__(self) -> None:
        super().__init__(message="手机号或密码错误", code=40101, http_status=401)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "未登录或令牌无效") -> None:
        super().__init__(message=message, code=40100, http_status=401)
