"""目录依据模式：上下文拼装与提示词分支（零 LLM）。"""

from __future__ import annotations

from app.domains.plan.context import (
    format_catalog_block,
    outline_system_prompt,
    outline_user_prompt,
    resolve_catalog_basis,
)


def test_resolve_tech_dir_basis() -> None:
    mode, lines = resolve_catalog_basis(
        {
            "basis_mode": "tech_dir",
            "tech_dir": ["一、总体说明", "二、质量保证"],
            "toc": ["第一章邀请函"],
        }
    )
    assert mode == "tech_dir"
    assert lines == ["一、总体说明", "二、质量保证"]
    block = format_catalog_block(mode, lines)
    assert "按技术标目录要求" in block
    assert "总体说明" in block


def test_resolve_existing_falls_back_to_toc() -> None:
    mode, lines = resolve_catalog_basis(
        {
            "basis_mode": "existing",
            "existing_toc": [],
            "toc": ["第一章 工程概况", "第二章 部署"],
        }
    )
    assert mode == "existing"
    assert "工程概况" in lines[0]


def test_resolve_score_has_empty_catalog() -> None:
    mode, lines = resolve_catalog_basis({"basis_mode": "score", "toc": ["第一章"]})
    assert mode == "score"
    assert lines == []


def test_outline_prompts_branch_by_mode() -> None:
    score_sys = outline_system_prompt("score")
    tech_sys = outline_system_prompt("tech_dir")
    assert "以评分项为骨架" in score_sys
    assert "目录模板要求" in tech_sys
    assert "不要抛开目录依据" in tech_sys

    user = outline_user_prompt(
        plan_text="规划",
        parse_ctx="目录依据模式：按已有目录生成",
        basis_mode="existing",
    )
    assert "必须覆盖「目录依据」" in user
    assert "写作规划" in user
