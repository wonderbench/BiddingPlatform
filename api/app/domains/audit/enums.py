"""标书审核枚举。"""

from enum import Enum


class AuditProjectStatus(str, Enum):
    DRAFT = "draft"
    PARSING = "parsing"
    READY_CHECK = "ready_check"
    CHECKING = "checking"
    DONE = "done"
    FAILED = "failed"


class AuditFindingSeverity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class AuditFindingStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"
