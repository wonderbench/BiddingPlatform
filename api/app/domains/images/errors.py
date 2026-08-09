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


class ImageInUseError(AppError):
    """图片仍被章节正文引用，禁止删除。"""

    def __init__(self, locations: list[dict[str, Any]] | None = None) -> None:
        super().__init__(
            message="图片仍被章节引用，无法删除",
            code=40987,
            http_status=409,
            data={"locations": locations or []},
        )
