"""Job 类型与状态枚举。"""

from enum import StrEnum


class JobType(StrEnum):
    PARSE_MINERU = "parse_mineru"
    PARSE_MARKDOWN = "parse_markdown"
    EXTRACT_STRUCTURE = "extract_structure"
    GEN_PLAN = "gen_plan"
    GEN_OUTLINE = "gen_outline"
    GEN_OUTLINE_DIRECTIONS = "gen_outline_directions"
    GEN_OUTLINE_DIRECTION_ONE = "gen_outline_direction_one"
    GEN_OUTLINE_CHAPTER_PREVIEW = "gen_outline_chapter_preview"
    OUTLINE_AI_EXPAND = "outline_ai_expand"  # add_child | add_sibling
    OUTLINE_AI_OPTIMIZE = "outline_ai_optimize"
    OUTLINE_AI_DIFF = "outline_ai_diff"  # node or whole-tree (node_id null / mode=all_l1)
    ALLOC_WORD_LENGTH = "alloc_word_length"  # smart 篇幅：落叶字数后 worker 内推进 WRITE
    GEN_OUTLINE_PIPELINE = "gen_outline_pipeline"  # Step3：directions → tree → 可选 alloc
    WRITE_CHAPTERS = "write_chapters"
    REWRITE_CHAPTER = "rewrite_chapter"
    EXPORT_DOCX = "export_docx"
    AUDIT_EXTRACT_FRAMEWORK = "audit_extract_framework"
    AUDIT_CONTENT_QC = "audit_content_qc"
    ENRICH_KNOWLEDGE = "enrich_knowledge"
    PARSE_KNOWLEDGE = "parse_knowledge"


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobOutcome(StrEnum):
    """业务结果语义（写入 result.outcome；部分成功不等于 status 分裂）。"""

    SUCCEEDED = "succeeded"
    SUCCEEDED_WITH_ERRORS = "succeeded_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"
