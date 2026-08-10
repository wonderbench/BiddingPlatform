"""Prompt 快照消费、事实 allowlist、智能档位钳制、依据章覆盖 — 评审跟进最小测试。"""

from __future__ import annotations

import pytest

from app.domains.chapters.validators import (
    collect_fact_allowlist,
    find_unsupported_facts,
    validate_chapter_markdown,
)
from app.domains.outline.basis_coverage import (
    assert_basis_chapter_coverage,
    missing_basis_chapters,
)
from app.domains.outline.models import OutlineNode
from app.domains.outline.word_length import (
    CHAPTER_LEAF_GEAR_CAP,
    SEGMENT_WORD_GEARS,
    SMART_SEGMENT_WORD_GEARS,
    apply_llm_gear_assignments,
    apply_smart_weight_gears,
    clamp_smart_gear,
)
from app.integrations.llm.prompts import (
    CURRENT,
    PromptVersionUnavailableError,
    resolve_job_prompt_snapshot,
)


def test_resolve_job_prompt_snapshot_with_and_without() -> None:
    snap = resolve_job_prompt_snapshot(
        {
            "prompt_snapshot": {
                "key": "plan.generate",
                "version": CURRENT["plan.generate"],
                "effective_biz_type": "道路养护",
            }
        },
        "plan.generate",
    )
    assert snap.resolved_at_execution is False
    assert snap.version == CURRENT["plan.generate"]
    assert snap.biz_type == "道路养护"

    legacy = resolve_job_prompt_snapshot({}, "chapter.write")
    assert legacy.resolved_at_execution is True
    assert legacy.version == CURRENT["chapter.write"]

    with pytest.raises(PromptVersionUnavailableError):
        resolve_job_prompt_snapshot(
            {"prompt_snapshot": {"key": "plan.generate", "version": "v99"}},
            "plan.generate",
        )


def test_unsupported_number_detects_new_jtg() -> None:
    allow = collect_fact_allowlist("依据 JTG 3432-2024，预算 100万元。")
    unsupported = find_unsupported_facts(
        "拟执行 JTG/T 3610-2019 与 JTG 3432-2024，预算 100万元。",
        allow,
    )
    assert any("3610" in x for x in unsupported)
    assert not any("3432" in x for x in unsupported)

    failed = validate_chapter_markdown(
        "拟执行 JTG/T 3610-2019。",
        title="质量",
        fact_allowlist=allow,
    )
    assert failed.status == "failed"
    assert "unsupported_number" in failed.flags


def test_smart_gear_clamped_to_3600() -> None:
    assert CHAPTER_LEAF_GEAR_CAP == 3600
    assert max(SMART_SEGMENT_WORD_GEARS) == 3600
    # 表内可保留历史大档供 snap_gear；智能路径与写章入口均钳制 ≤3600
    assert 4500 in SEGMENT_WORD_GEARS
    gear, clamped = clamp_smart_gear(7200)
    assert gear == 3600 and clamped

    leaves = [
        OutlineNode(
            id="a1",
            project_id="p",
            parent_id=None,
            title="a",
            level=1,
            target_words=0,
            sort=0,
            score_refs_json='["s1"]',
        )
    ]
    apply_smart_weight_gears(leaves, score_points={"s1": 100.0})
    assert leaves[0].target_words <= 3600

    apply_llm_gear_assignments(leaves, {"a1": (5400, "详述")}, score_points={})
    assert leaves[0].target_words == 3600
    assert "3600" in (leaves[0].word_length_basis or "")


def test_basis_coverage_fails_when_level1_missing() -> None:
    nodes = [
        OutlineNode(
            id="1",
            project_id="p",
            parent_id=None,
            title="一、质量管理",
            level=1,
            target_words=0,
            sort=0,
        ),
        OutlineNode(
            id="2",
            project_id="p",
            parent_id="1",
            title="（一）巡检",
            level=2,
            target_words=0,
            sort=1,
        ),
    ]
    missing = missing_basis_chapters(nodes, ["质量管理", "进度控制"])
    assert missing == ["进度控制"]
    with pytest.raises(ValueError, match="未覆盖"):
        assert_basis_chapter_coverage(
            nodes, basis_mode="tech_dir", catalog_chapters=["质量管理", "进度控制"]
        )
    # score 模式不硬拦
    assert_basis_chapter_coverage(
        nodes, basis_mode="score", catalog_chapters=["进度控制"]
    )
