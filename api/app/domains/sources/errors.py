"""源文件域错误。"""

from app.core.errors import AppError


class SourceNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="源文件不存在", code=40420, http_status=404)


class SourceUploadError(AppError):
    def __init__(self, message: str = "源文件上传失败") -> None:
        super().__init__(message=message, code=40030, http_status=400)
