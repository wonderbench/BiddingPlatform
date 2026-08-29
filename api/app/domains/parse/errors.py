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
            data={"required_acknowledgements": ["empty_scores"]},
        )


class OverviewIncompleteError(AppError):
    """概况缺少必填字段。"""

    def __init__(self, message: str = "请先完善项目概况（名称与摘要）后再进入规划") -> None:
        super().__init__(message=message, code=40042, http_status=400)


class LowConfidenceConfirmRequiredError(AppError):
    """存在低置信废标/否决项时须二次确认。"""

    def __init__(self) -> None:
        super().__init__(
            message="存在低置信废标/否决项，请复核后勾选确认继续。",
            code=40043,
            http_status=400,
            data={"required_acknowledgements": ["low_confidence"]},
        )


class ParseConfirmRequiredError(AppError):
    """一次返回全部待确认门禁，避免前端只 ack 一项后无限循环。"""

    def __init__(self, required: list[str]) -> None:
        needed = list(dict.fromkeys(required))
        if needed == ["empty_scores"]:
            code = 40041
            message = "评分标准为空，确认按自建目录写作？请勾选确认后继续。"
        elif needed == ["low_confidence"]:
            code = 40043
            message = "存在低置信废标/否决项，请复核后勾选确认继续。"
        else:
            code = 40047
            message = "须同时确认空评分与低置信否决项后才能进入规划。"
        super().__init__(
            message=message,
            code=code,
            http_status=400,
            data={"required_acknowledgements": needed},
        )


class MarkdownOverwriteRejectedError(AppError):
    """非手工来源禁止用概况补录覆盖完整招文 Markdown。"""

    def __init__(self) -> None:
        super().__init__(
            message="当前招文来自自动解析，保存补录仅更新概况/评分等结构字段，不可覆盖完整 Markdown。",
            code=40044,
            http_status=400,
        )


class ParseIndustryIncompleteError(AppError):
    """解析确认前工程类别未确认完备（含历史「工程」、其他缺详情、监理检测缺子型）。"""

    def __init__(self, message: str = "请先确认工程类别及相关详情后再进入规划") -> None:
        super().__init__(message=message, code=40045, http_status=400)


class LotLockedError(AppError):
    """解析确认后标段已锁定；更换须回退解析步。"""

    def __init__(self) -> None:
        super().__init__(
            message="标段已锁定。更换标段将回退到解析步骤并作废规划、目录与正文。",
            code=40947,
            http_status=409,
        )


class ParseVersionConflictError(AppError):
    def __init__(self) -> None:
        super().__init__(message="解析结果已被更新，请重新读取后再保存", code=40946, http_status=409)
