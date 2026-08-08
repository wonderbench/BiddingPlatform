"""知识库域错误。"""

from app.core.errors import AppError


class KnowledgeNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="知识库条目不存在", code=40480, http_status=404)


class KnowledgeUploadError(AppError):
    def __init__(self, message: str = "知识库上传失败") -> None:
        super().__init__(message=message, code=40080, http_status=400)


class KnowledgeReparseError(AppError):
    def __init__(self, message: str = "知识库重解析失败") -> None:
        super().__init__(message=message, code=40081, http_status=400)
