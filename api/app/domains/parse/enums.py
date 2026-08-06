"""解析状态与模式。"""

from enum import StrEnum


class ParseMode(StrEnum):
    MINERU = "mineru"
    MARKDOWN = "markdown"


class ParseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    MANUAL = "manual"
