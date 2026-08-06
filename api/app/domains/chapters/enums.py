"""章节状态枚举。"""

from enum import StrEnum


class ChapterStatus(StrEnum):
    EMPTY = "empty"
    GENERATING = "generating"
    DRAFT = "draft"
    DONE = "done"
    FAILED = "failed"
