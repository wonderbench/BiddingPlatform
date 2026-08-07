"""解析状态与模式。"""

from enum import StrEnum


class ParseMode(StrEnum):
    MINERU = "mineru"
    MARKDOWN = "markdown"


class ParseQualityTier(StrEnum):
    """解析质量档：轻量仅启发式；高质量叠加 LLM 评分增强。"""

    LIGHT = "light"
    QUALITY = "quality"


class ParseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    MANUAL = "manual"
