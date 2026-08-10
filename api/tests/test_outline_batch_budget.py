"""目录分批节点预算切分（对齐参考密度，每批 hi 保底 16）。"""

from __future__ import annotations

import pytest

from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.json_util import reject_if_finish_length
from app.integrations.llm.prompts.outline import (
    allocate_batch_node_budgets,
    direction_char_budget,
    is_priority_direction_chapter,
    node_count_budget,
    outline_max_tokens,
    theme_block_budget,
    theme_block_budget_for_titles,
)


def test_node_count_budget_aligns_reference_density() -> None:
    """8 章：lo=64、hi=176，约每章 22 节点上限。"""
    assert node_count_budget(8) == (64, 176)
    assert node_count_budget(1) == (8, 22)
    lo, hi = node_count_budget(34)
    assert lo == hi == 220


def test_outline_llm_nodes_max_aligns_budget_cap() -> None:
    """校验硬顶须覆盖 node_count_budget，避免合并超 120 时整树落库失败。"""
    from app.domains.outline.llm_schemas import OUTLINE_NODES_MAX

    assert OUTLINE_NODES_MAX == node_count_budget(999)[1] == 220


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


def test_allocate_batch_node_budgets_priority_weight_relations() -> None:
    """重点章权重×2：关系断言（不锁死绝对值；合计可能因 hi≥16 保底放大）。"""
    titles = [
        "监理服务总体方案",
        "项目关键点和风险点的分析和控制策略",
        "进度控制",
        "成本控制",
        "质量控制",
        "安全控制",
        "组织协调",
        "人员配置方案",
        "项目总监能力",
    ]
    weights = [2 if is_priority_direction_chapter(t) else 1 for t in titles]
    assert weights[0] == 2 and weights[1] == 2
    assert weights[2] == 1
    budgets = allocate_batch_node_budgets(len(titles), weights)
    assert len(budgets) == len(titles)
    pri_his = [budgets[i][1] for i, w in enumerate(weights) if w == 2]
    light_his = [budgets[i][1] for i, w in enumerate(weights) if w == 1]
    assert pri_his and light_his
    assert min(pri_his) > max(light_his)
    assert min(light_his) >= 16
    assert min(pri_his) >= max(light_his) * 1.5


def test_outline_max_tokens_scales_with_budget() -> None:
    assert outline_max_tokens(8) == 1800
    assert outline_max_tokens(22) == 2140
    assert outline_max_tokens(200) == 12000


def test_priority_direction_char_budget() -> None:
    assert is_priority_direction_chapter("项目关键点和风险点的分析和控制策略")
    assert direction_char_budget("监理服务总体方案") == (900, 1600)
    assert direction_char_budget("进度控制") == (500, 800)


def test_theme_block_budget_tiers() -> None:
    assert theme_block_budget("监理服务总体方案") == (6, 8)
    assert theme_block_budget("项目关键点和风险点的分析和控制策略") == (3, 8)
    assert theme_block_budget("进度控制") == (2, 4)
    assert theme_block_budget_for_titles(["总体方案", "进度控制"]) == (6, 8)
    assert theme_block_budget_for_titles(["关键点分析", "进度控制"]) == (3, 8)
    assert theme_block_budget_for_titles(["进度控制", "成本控制"]) == (2, 4)


def test_chapter_subtree_preview_budget_aligns_batch() -> None:
    """单章预览预算与分批同源：重点章 hi 明显高于轻章，且 max_tokens 随 hi 放大。"""
    from app.integrations.llm.prompts.outline import (
        chapter_subtree_node_budget,
        outline_max_tokens,
        render_outline_preview,
    )

    n = 9
    pri_lo, pri_hi = chapter_subtree_node_budget("监理服务总体方案", total_chapters=n)
    light_lo, light_hi = chapter_subtree_node_budget("进度控制", total_chapters=n)
    assert pri_hi > light_hi
    assert light_hi >= 16
    assert pri_hi >= 33
    rendered = render_outline_preview(
        chapter_title="监理服务总体方案",
        total_chapters=n,
    )
    assert rendered.max_tokens == outline_max_tokens(pri_hi)
    assert rendered.max_tokens > 2000
    assert str(pri_hi) in rendered.messages[0].content


def test_finish_length_raises_llm_error() -> None:
    """finish_length → LlmError；调用方应标 retryable=False（不经 handlers 导入，避免无关依赖）。"""
    llm_out = LlmResult(
        content='{"nodes":[]}',
        usage=LlmUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        finish_reason="length",
    )
    with pytest.raises(LlmError) as li:
        reject_if_finish_length(llm_out, kind="目录")
    assert "截断不完整" in li.value.message
