"""导出域错误。"""

from typing import Any

from app.core.errors import AppError


class ExportNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="导出记录不存在", code=40471, http_status=404)


class ExportBlockedError(AppError):
    def __init__(self, message: str = "暂无可导出的正文内容") -> None:
        super().__init__(message=message, code=40071, http_status=400)


class ExportNotReadyError(AppError):
    def __init__(self, message: str = "导出尚未完成") -> None:
        super().__init__(message=message, code=40072, http_status=400)


class ExportImageInvalidError(AppError):
    """存在失效图库图片且未确认占位导出。"""

    def __init__(
        self,
        message: str = "正文含失效图片，请确认后以占位符导出",
        issues: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            code=40073,
            http_status=400,
            data={"image_issues": issues or []},
        )


class ExportQcBlockedError(AppError):
    """存在 error 级质检问题且未显式确认。"""

    def __init__(
        self,
        qc_error_count: int,
        message: str = "正文存在严重质检问题，请处理或确认后继续导出",
    ) -> None:
        super().__init__(
            message=message,
            code=40074,
            http_status=400,
            data={"qc_error_count": qc_error_count},
        )
