"""章节域错误。"""

from app.core.errors import AppError


class ChapterNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="章节不存在", code=40461, http_status=404)


class ChapterBlockedError(AppError):
    def __init__(self, message: str = "请先完成方案目录后再撰写正文") -> None:
        super().__init__(message=message, code=40061, http_status=400)


class ChapterWriteError(AppError):
    def __init__(self, message: str = "无法启动章节编写") -> None:
        super().__init__(message=message, code=40062, http_status=400)


class ChapterBusyError(AppError):
    """业务码 NODE_BUSY：叶子章节正在生成时拒绝并发写入。"""

    def __init__(self, message: str = "该段正在生成中") -> None:
        super().__init__(message=message, code=40963, http_status=409)


class ChapterVersionConflictError(AppError):
    """正文已被他人/任务更新，拒绝覆盖。"""

    def __init__(self, message: str = "章节版本冲突，请刷新后重试") -> None:
        super().__init__(message=message, code=40964, http_status=409)
