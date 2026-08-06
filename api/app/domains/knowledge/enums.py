"""知识库状态枚举。"""

from enum import StrEnum


class KnowledgeStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"
