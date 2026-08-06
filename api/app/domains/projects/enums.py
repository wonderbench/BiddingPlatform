"""项目步骤与相关枚举。"""

from enum import StrEnum


class ProjectStep(StrEnum):
    DRAFT = "draft"
    EXTRACT = "extract"
    PLAN = "plan"
    OUTLINE = "outline"
    WRITE = "write"
    EXPORT = "export"
