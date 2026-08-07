"""解析域错误。"""

from app.core.errors import AppError


class ParseResultNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="解析结果不存在", code=40430, http_status=404)


class ParseStartError(AppError):
    def __init__(self, message: str = "无法启动解析") -> None:
        super().__init__(message=message, code=40040, http_status=400)


class EmptyScoresConfirmRequiredError(AppError):
    """评分为空时须显式确认「按自建目录写作」。"""

    def __init__(self) -> None:
        super().__init__(
            message="评分标准为空，确认按自建目录写作？请勾选确认后继续。",
            code=40041,
            http_status=400,
        )
