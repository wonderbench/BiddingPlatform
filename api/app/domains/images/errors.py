"""图片库域错误。"""

from typing import Any

from app.core.errors import AppError


class GalleryNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="图库不存在", code=40485, http_status=404)


class GalleryImageNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="图片不存在", code=40486, http_status=404)


class GalleryUploadError(AppError):
    def __init__(self, message: str = "图片上传失败") -> None:
        super().__init__(message=message, code=40085, http_status=400)


class GallerySystemReadOnlyError(AppError):
    """系统预置图库仅允许 seed 写入，HTTP API 一律只读。"""

    def __init__(self) -> None:
        super().__init__(message="系统图库为只读，不可修改", code=40385, http_status=403)


class GalleryMetaInvalidError(AppError):
    def __init__(self, message: str = "图片元数据不合法") -> None:
        super().__init__(message=message, code=40091, http_status=400)


class ImageInUseError(AppError):
    """图片仍被章节正文引用，禁止删除。"""

    def __init__(self, locations: list[dict[str, Any]] | None = None) -> None:
        super().__init__(
            message="图片仍被章节引用，无法删除；请在「使用位置」中查看并移除引用后再删除",
            code=40987,
            http_status=409,
            data={"locations": locations or []},
        )


class DiagramNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="流程图项目不存在", code=40488, http_status=404)


class DiagramSourceInvalidError(AppError):
    def __init__(self, message: str = "流程图源码不符合要求") -> None:
        super().__init__(message=message, code=40088, http_status=400)


class DiagramVersionConflictError(AppError):
    def __init__(self) -> None:
        super().__init__(message="流程图版本已变化，请刷新后重试", code=40988, http_status=409)


class DiagramPngInvalidError(AppError):
    def __init__(self, message: str = "发布图片校验失败") -> None:
        super().__init__(message=message, code=40089, http_status=400)


class DiagramGalleryLockedError(AppError):
    def __init__(self) -> None:
        super().__init__(message="已发布流程图不能更换目标图库", code=40989, http_status=409)


class DiagramNotPublishableError(AppError):
    def __init__(self) -> None:
        super().__init__(message="流程图源码为空或没有可发布内容", code=40090, http_status=400)


class DiagramIdempotencyMismatchError(AppError):
    def __init__(self) -> None:
        super().__init__(message="幂等键已用于不同的发布请求", code=40991, http_status=409)


class DiagramIdempotencyPendingError(AppError):
    def __init__(self) -> None:
        super().__init__(message="相同发布请求正在处理中", code=40992, http_status=409)
