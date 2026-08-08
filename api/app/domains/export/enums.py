"""导出状态与预设。"""

from enum import StrEnum


class ExportStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExportProfile(StrEnum):
    """导出样式预设：普通明标 / 表格强化 / 暗标。"""

    NORMAL = "normal"
    TABLE = "table"
    BLIND = "blind"
