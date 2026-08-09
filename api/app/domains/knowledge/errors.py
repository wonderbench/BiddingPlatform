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


class KnowledgePolicyInvalidError(AppError):
    def __init__(self, message: str = "知识引用策略不合法") -> None:
        super().__init__(message=message, code=40082, http_status=400)


class KnowledgeReferenceInvalidError(AppError):
    def __init__(self, message: str = "知识引用无效或不存在") -> None:
        super().__init__(message=message, code=40083, http_status=400)


class KnowledgeReferenceNotReadyError(AppError):
    def __init__(self, message: str = "知识资料尚未就绪，不可引用") -> None:
        super().__init__(message=message, code=40084, http_status=400)


class KnowledgeInUseError(AppError):
    """资料仍被项目/章节策略引用，禁止删除。"""

    def __init__(self, locations: list[dict] | None = None) -> None:
        super().__init__(
            message="知识资料仍被引用，无法删除",
            code=40988,
            http_status=409,
            data={"locations": locations or []},
        )
