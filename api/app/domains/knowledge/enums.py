"""知识库状态与作用域枚举。"""

from enum import StrEnum


class KnowledgeStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"
    PROCESSING = "processing"


class KnowledgeScope(StrEnum):
    USER = "user"
    SYSTEM = "system"
