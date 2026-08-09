"""切片 D：规划/目录行业 Profile、DTO、评分预算最小测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domains.outline.llm_schemas import DirectionsLlmOutput, OutlineLlmOutput
from app.domains.plan.context_budget import (
    PLAN_CONTEXT_BUDGET,
    SCORE_INDEX_COLLAPSE_CHARS,
    assemble_plan_context_parts,
    format_score_short_index,
)
from app.domains.plan.validators import validate_plan_markdown
from app.domains.projects.enums import EngineeringIndustry
from app.integrations.llm.prompts.industry import format_industry_profile_text
from app.integrations.llm.prompts.outline import (
    render_outline_directions,
    render_outline_generate,
    render_outline_word_length,
)
from app.integrations.llm.prompts.plan import render_plan_generate


def test_seven_industry_profiles_inject_once() -> None:
    for industry in EngineeringIndustry:
        rendered = render_plan_generate(
            project_meta="项目名称：样例",
            hard_facts="编号：X-1",
            catalog_basis="按评分",
            score_index="1. [a] 质量（5分）",
            priority_score_details="（无）",
            overview="概况",
            tender_excerpt="招文",
            biz_type=industry.value,
            biz_subtype="监理" if industry == EngineeringIndustry.SUPERVISION_TESTING else None,
            biz_detail="智慧停车" if industry == EngineeringIndustry.OTHER else None,
        )
        system = rendered.messages[0].content
        profile = format_industry_profile_text(
            industry.value,
            subtype="监理" if industry == EngineeringIndustry.SUPERVISION_TESTING else None,
            biz_detail="智慧停车" if industry == EngineeringIndustry.OTHER else None,
        )
        assert profile is not None
        assert system.count(profile.split("\n")[0][:20]) == 1
        # 公共基础不含另一行业专属正文
        if industry != EngineeringIndustry.ROAD_MAINTENANCE:
            assert "日常巡查、病害识别" not in system or industry == EngineeringIndustry.ROAD_MAINTENANCE
        assert rendered.version == "v6"
        assert rendered.industry_profile_version == "v1"


def test_directions_dto_id_matching() -> None:
    dto = DirectionsLlmOutput.model_validate(
        {
            "items": [
                {
                    "chapter_id": "c1",
                    "title": "第一章",
                    "content": "1. 主题\n(1) a\n(2) b\n2. 下一\n(1) c\n(2) d",
                },
                {
                    "chapter_id": "c2",
                    "title": "第二章",
                    "content": "1. 主题\n(1) a\n(2) b\n2. 下一\n(1) c\n(2) d",
                },
            ]
        }
    )
    dto.assert_matches_chapters([("c1", "第一章"), ("c2", "第二章")])
    with pytest.raises(ValueError, match="chapter_key"):
        dto.assert_matches_chapters([("x1", "第一章"), ("c2", "第二章")])


def test_outline_node_parent_validation() -> None:
    ok = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "n1",
                    "parent_key": None,
                    "title": "第一章 概况",
                    "level": 1,
                    "score_refs": ["s1"],
                },
                {
                    "node_key": "n2",
                    "parent_key": "n1",
                    "title": "第一节 范围",
                    "level": 2,
                    "score_refs": [],
                },
            ]
        }
    )
    assert len(ok.nodes) == 2
    with pytest.raises(ValidationError):
        OutlineLlmOutput.model_validate(
            {
                "nodes": [
                    {
                        "node_key": "n2",
                        "parent_key": "missing",
                        "title": "坏节点标题够长",
                        "level": 2,
                        "score_refs": [],
                    }
                ]
            }
        )


def test_score_index_budget_with_many_items() -> None:
    scores = [
        {
            "id": f"s{i}",
            "name": f"评分项名称{i}",
            "points": 1,
            "detail": "细则" * 80,
            "section": f"大项{i // 40}",
        }
        for i in range(500)
    ]
    index = format_score_short_index(scores, limit=500)
    # 短索引不得带入评分项 detail 长文
    assert "细则细则" not in index
    assert "按大项折叠" in index or "分批" in index or len(index) <= SCORE_INDEX_COLLAPSE_CHARS
    parts, truncated = assemble_plan_context_parts(
        hard_facts="硬事实" * 10,
        overview="概况" * 100,
        catalog_basis="目录" * 50,
        score_index=index,
        priority_score_details="细则" * 200,
        tender_excerpt="招文" * 5000,
        budget=PLAN_CONTEXT_BUDGET,
    )
    total = sum(len(v) for v in parts.values())
    assert total <= PLAN_CONTEXT_BUDGET
    assert truncated is True or total < PLAN_CONTEXT_BUDGET


def test_plan_markdown_validator_required_h2() -> None:
    good = (
        "# 样例项目规划方案\n\n"
        "## 一、项目总体认知与响应\n内容\n"
        "## 二、总体实施或服务路径\n内容\n"
        "## 三、组织与职责\n内容\n"
    )
    # 篇幅门禁关闭时只查结构
    r = validate_plan_markdown(good, require_length=False)
    assert r.ok
    bad = validate_plan_markdown("# 只有标题\n", require_length=False)
    assert not bad.ok
    length_fail = validate_plan_markdown(good, finish_reason="length", require_length=False)
    assert not length_fail.ok


def test_outline_renderers_use_current_versions() -> None:
    d = render_outline_directions(
        chapters_payload="- id=c1｜章A",
        plan_excerpt="规划",
        relevant_context="事实",
        biz_type="道路养护",
        chapter_count=1,
    )
    assert d.key == "outline.directions"
    assert d.version == "v2"
    assert "道路设施运营养护" in d.messages[0].content
    g = render_outline_generate(
        catalog_basis="依据",
        directions="方向",
        plan_excerpt="规划",
        score_catalog="评分",
        hard_facts="事实",
        chapter_count=5,
        biz_type="房建工程",
    )
    assert g.version == "v2"
    assert "node_key" in g.messages[0].content
    w = render_outline_word_length(
        allowed_gears="900, 1200",
        score_catalog="评分",
        leaf_payload="叶子",
        biz_type="桥梁隧道",
    )
    assert w.version == "v2"
    # complexity 模式：仅 hint，不含完整施工组织 Profile 长文
    assert "结构安全、专项工法" in w.messages[0].content or "提高篇幅" in w.messages[0].content
