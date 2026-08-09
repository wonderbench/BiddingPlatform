"""目录域共享常量。"""

from __future__ import annotations

from app.domains.jobs.enums import JobType

# 会改写编写方向 / 目录树 / 篇幅的 Job；busy、回退取消、项目进行中列表共用
OUTLINE_MUTATING_JOB_TYPES: list[str] = [
    JobType.GEN_OUTLINE.value,
    JobType.GEN_OUTLINE_DIRECTIONS.value,
    JobType.GEN_OUTLINE_DIRECTION_ONE.value,
    JobType.GEN_OUTLINE_CHAPTER_PREVIEW.value,
    JobType.GEN_OUTLINE_PIPELINE.value,
    JobType.OUTLINE_AI_EXPAND.value,
    JobType.OUTLINE_AI_OPTIMIZE.value,
    JobType.OUTLINE_AI_DIFF.value,
    JobType.ALLOC_WORD_LENGTH.value,
]

# 整树覆盖时禁止并发的子集（生成中禁止 replace）
OUTLINE_REPLACE_BUSY_JOB_TYPES: list[str] = [
    JobType.GEN_OUTLINE.value,
    JobType.GEN_OUTLINE_DIRECTIONS.value,
    JobType.GEN_OUTLINE_PIPELINE.value,
    JobType.ALLOC_WORD_LENGTH.value,
    JobType.OUTLINE_AI_DIFF.value,
    JobType.OUTLINE_AI_OPTIMIZE.value,
]
