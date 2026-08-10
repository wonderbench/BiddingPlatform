"""目录分批节点预算切分（对齐参考密度，每批 hi 保底 16）。"""

from __future__ import annotations

import pytest

from app.domains.outline.handlers import OutlineJobError
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.json_util import reject_if_finish_length
from app.integrations.llm.prompts.outline import (
    allocate_batch_node_budgets,
    direction_char_budget,
    is_priority_direction_chapter,
    node_count_budget,
    outline_max_tokens,
)


def test_node_count_budget_aligns_reference_density() -> None:
    """8 章：lo=64、hi=176，约每章 22 节点上限。"""
    assert node_count_budget(8) == (64, 176)
    assert node_count_budget(1) == (8, 22)
    lo, hi = node_count_budget(34)
    assert lo == hi == 220


def test_allocate_batch_node_budgets_eight_chapters() -> None:
    """8 章各批 size=1：每批约 22，合计等于全树 hi。"""
    global_lo, global_hi = node_count_budget(8)
    budgets = allocate_batch_node_budgets(8, [1] * 8)
    assert len(budgets) == 8
    for b_lo, b_hi in budgets:
        assert b_lo >= 2
        assert b_hi >= 16
        assert b_lo <= b_hi
    assert sum(h for _, h in budgets) == global_hi
    assert global_lo == 64
    assert budgets[0] == (8, 22)


def test_outline_max_tokens_scales_with_budget() -> None:
    assert outline_max_tokens(8) == 1800
    assert outline_max_tokens(22) == 2140
    assert outline_max_tokens(200) == 12000


def test_priority_direction_char_budget() -> None:
    assert is_priority_direction_chapter("项目关键点和风险点的分析和控制策略")
    assert direction_char_budget("监理服务总体方案") == (900, 1400)
    assert direction_char_budget("进度控制") == (500, 800)


def test_finish_length_outline_job_error_not_retryable() -> None:
    """finish_length → OutlineJobError(retryable=False)，与 Plan 侧一致。"""
    llm_out = LlmResult(
        content='{"nodes":[]}',
        usage=LlmUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        finish_reason="length",
    )
    with pytest.raises(LlmError) as li:
        reject_if_finish_length(llm_out, kind="目录")
    err = OutlineJobError(li.value.message, retryable=False)
    assert err.retryable is False
    assert "截断不完整" in err.message
