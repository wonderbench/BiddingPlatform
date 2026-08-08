"""AI 设置域错误。"""

from app.core.errors import AppError


class ProviderNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="模型提供商不存在", code=40402, http_status=404)


class ModelNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="模型不存在", code=40403, http_status=404)


class ConnectionTestError(AppError):
    def __init__(self, message: str = "连接测试失败") -> None:
        super().__init__(message=message, code=40021, http_status=400)


class ApiKeyConfigForbiddenError(AppError):
    def __init__(self) -> None:
        super().__init__(message="仅管理端可配置 API Key", code=40312, http_status=403)


class UnsupportedProviderProtocolError(AppError):
    def __init__(self, message: str = "当前仅支持 OpenAI 兼容协议") -> None:
        super().__init__(message=message, code=40022, http_status=400)
