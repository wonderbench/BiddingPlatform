"""规划域错误。"""

from app.core.errors import AppError


class PlanNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="写作规划不存在", code=40450, http_status=404)


class PlanGenerateError(AppError):
    def __init__(self, message: str = "无法启动规划生成") -> None:
        super().__init__(message=message, code=40050, http_status=400)


class PlanVersionConflictError(AppError):
    def __init__(self) -> None:
        super().__init__(message="规划稿版本冲突，请刷新后重试", code=40941, http_status=409)


class PlanBusyError(AppError):
    def __init__(self, message: str = "规划正在生成，请稍后再保存") -> None:
        super().__init__(message=message, code=40942, http_status=409)


class PlanNotReadyError(AppError):
    def __init__(self, message: str = "规划未就绪，请编辑保存后再确认") -> None:
        super().__init__(message=message, code=40943, http_status=409)


class PlanDraftNotEditableError(AppError):
    """未修改的失败草稿原文不得直接正式化。"""

    def __init__(self, message: str = "当前为失败草稿原文，请先编辑后再保存") -> None:
        super().__init__(message=message, code=40944, http_status=409)


class PlanValidationError(AppError):
    """正式规划未通过结构校验，且未提供人工覆盖。"""

    def __init__(self, message: str = "规划结构不完整，请补充后确认或显式覆盖") -> None:
        super().__init__(message=message, code=40051, http_status=400)
