"""知识库状态、作用域与类目枚举。"""

from enum import StrEnum


class KnowledgeStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"
    PROCESSING = "processing"


class KnowledgeEnrichStatus(StrEnum):
    """元数据富化状态（与解析 status 独立）。"""

    PENDING = "pending"
    ENRICHING = "enriching"
    READY = "ready"
    FAILED = "failed"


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


class KnowledgeRetrievalMode(StrEnum):
    """写作注入证据上的有效召回模式（区分节点/项目白名单）。"""

    PROJECT_SELECTED = "project_selected"
    NODE_SELECTED = "node_selected"
    AUTO = "auto"
    NONE = "none"
    LEGACY_UNVERIFIABLE = "legacy_unverifiable"


# 列表过滤「未分类」（用户上传未填）
UNCATEGORIZED = "uncategorized"

CATEGORY_DIR_NAMES = frozenset(c.value for c in KnowledgeCategory)
