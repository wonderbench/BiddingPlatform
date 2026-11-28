"""Worker 派发表：所有 JobType（含已入队的历史类型串）必须有处理器。"""

from __future__ import annotations

import app.domains.outline.handlers as outline_handlers
from app.domains.jobs.enums import JobType
from app.worker import HANDLERS

# 生产库中可能已有这些类型串的排队 Job，枚举值与处理器不得删除
_OUTLINE_LEGACY_TYPES = {
    "gen_outline": "handle_gen_outline",
    "gen_outline_directions": "handle_gen_outline_directions",
    "gen_outline_direction_one": "handle_gen_outline_direction_one",
    "gen_outline_chapter_preview": "handle_gen_outline_chapter_preview",
    "gen_outline_pipeline": "handle_gen_outline_pipeline",
    "alloc_word_length": "handle_alloc_word_length",
}


def test_every_job_type_has_a_handler() -> None:
    missing = [t.value for t in JobType if t.value not in HANDLERS]
    assert missing == []
    assert set(HANDLERS) == {t.value for t in JobType}


def test_outline_type_strings_map_to_handlers() -> None:
    for type_str, name in _OUTLINE_LEGACY_TYPES.items():
        assert JobType(type_str).value == type_str
        assert HANDLERS[type_str] is getattr(outline_handlers, name)
