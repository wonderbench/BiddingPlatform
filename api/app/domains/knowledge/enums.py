"""知识库状态、作用域与类目枚举。"""

from enum import StrEnum


class KnowledgeStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"
    PROCESSING = "processing"


class KnowledgeScope(StrEnum):
    USER = "user"
    SYSTEM = "system"


class KnowledgeCategory(StrEnum):
    """资产页左栏类目；与 _system/{category}/ 子目录名对齐。"""

    CONSTRUCTION = "construction"
    MAINTENANCE = "maintenance"
    DESIGN = "design"
    TESTING = "testing"
    MANAGEMENT = "management"
    OTHER = "other"


class ProjectKnowledgeMode(StrEnum):
    """项目默认知识引用策略。"""

    AUTO = "auto"
    SELECTED = "selected"
    NONE = "none"


class OutlineNodeKnowledgeMode(StrEnum):
    """章节节点知识引用策略；inherit 解析为项目策略。"""

    INHERIT = "inherit"
    SELECTED = "selected"
    NONE = "none"


# 列表过滤「未分类」（用户上传未填）
UNCATEGORIZED = "uncategorized"

CATEGORY_DIR_NAMES = frozenset(c.value for c in KnowledgeCategory)
