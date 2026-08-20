"""目录域错误。"""

from app.core.errors import AppError


class OutlineNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="方案目录不存在", code=40451, http_status=404)


class OutlineGenerateError(AppError):
    def __init__(self, message: str = "无法启动目录生成") -> None:
        super().__init__(message=message, code=40051, http_status=400)


class OutlineDirectionNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="编写方向不存在", code=40452, http_status=404)


class OutlinePreviewInvalidError(AppError):
    def __init__(self, message: str = "章目录预览无效或为空") -> None:
        super().__init__(message=message, code=40052, http_status=400)


class OutlineNodeDeleteBlockedError(AppError):
    """删除仍有正文的目录节点时拒绝，避免 CASCADE 清空正式稿。"""

    def __init__(self, message: str = "目录节点仍有正文，禁止删除") -> None:
        super().__init__(message=message, code=40951, http_status=409)


class OutlineBusyError(AppError):
    """目录生成进行中禁止人工整树覆盖。"""

    def __init__(self, message: str = "目录正在生成，请稍后再保存") -> None:
        super().__init__(message=message, code=40952, http_status=409)


class OutlineVersionConflictError(AppError):
    def __init__(self) -> None:
        super().__init__(message="目录已被更新，请重新读取后再保存", code=40953, http_status=409)

