"""项目域错误。"""

from app.core.errors import AppError


class ProjectNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="项目不存在", code=40401, http_status=404)


class ProjectDeleteForbiddenError(AppError):
    def __init__(self) -> None:
        super().__init__(message="仅管理员可删除项目", code=40311, http_status=403)


class ProjectRollbackError(AppError):
    def __init__(self, message: str = "无法回退到目标步骤") -> None:
        super().__init__(message=message, code=40920, http_status=409)


class ProjectFactNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="项目事实不存在", code=40402, http_status=404)


class ProjectFactCandidateNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="候选值不存在或已被处理", code=40491, http_status=404)


class ProjectIndustryLockedError(AppError):
    """规划及之后禁止经通用 PATCH 改行业；须先回退到解析步骤。"""

    def __init__(
        self,
        message: str = "规划生成后不可直接修改工程类别，请先回退到解析步骤再确认",
    ) -> None:
        super().__init__(message=message, code=40921, http_status=409)


class ProjectSnapshotNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(message="回退快照不存在", code=40404, http_status=404)


class ProjectSnapshotRestoreError(AppError):
    def __init__(self, message: str = "快照内容无法恢复", reason: str | None = None) -> None:
        # reason 供前端区分：lot_unknown（可二次确认后恢复）/ lot_mismatch（必须先切回标段）
        super().__init__(
            message=message,
            code=40922,
            http_status=409,
            data={"reason": reason} if reason else None,
        )
