"""图片库域错误。"""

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
