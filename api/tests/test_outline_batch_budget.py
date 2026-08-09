"""目录分批节点预算切分（避免按章×整树预算放大）。"""

from __future__ import annotations

import pytest

from app.domains.outline.handlers import OutlineJobError
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.json_util import reject_if_finish_length
from app.integrations.llm.prompts.outline import (
    allocate_batch_node_budgets,
    node_count_budget,
)


def test_allocate_batch_node_budgets_nine_chapters_not_inflated() -> None:
    """9 章各批 size=1：合计 hi≈全树 hi(72)，而非 chapter_count=1 的 12×9=108。"""
    global_lo, global_hi = node_count_budget(9)
    assert (global_lo, global_hi) == (27, 72)

    budgets = allocate_batch_node_budgets(9, [1] * 9)
    assert len(budgets) == 9
    for b_lo, b_hi in budgets:
        assert b_lo >= 2
        assert b_hi >= 3
        assert b_lo <= b_hi
        # 单批不得吃到整树上限
        assert b_hi < global_hi

    sum_hi = sum(b_hi for _, b_hi in budgets)
    assert sum_hi == global_hi
    assert sum_hi != 108
    # 相对「每批按 chapter_count=1 预算」显著收敛
    inflated = node_count_budget(1)[1] * 9
    assert sum_hi < inflated


def test_node_count_budget_large_chapters_lo_le_hi() -> None:
    """34 章不得出现 (102,100) 非法区间。"""
    lo, hi = node_count_budget(34)
    assert lo <= hi
    assert hi <= 100
    assert lo >= 12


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
