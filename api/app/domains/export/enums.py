"""导出状态与预设。"""

from enum import StrEnum


class ExportStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExportProfile(StrEnum):
    """导出样式预设：普通明标 / 表格强化 / 自定义配置（wire 值 blind）。"""

    NORMAL = "normal"
    TABLE = "table"
    BLIND = "blind"


class DownloadFormat(StrEnum):
    """即时下载格式。"""

    DOCX = "docx"
    MARKDOWN = "md"
