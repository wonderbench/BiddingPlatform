"""切片 E：正文/重写/辅助工具行业化与门禁最小测试。"""

from __future__ import annotations

import pytest

from app.domains.chapters.validators import (
    extract_protected_facts,
    validate_chapter_markdown,
    validate_chapter_rewrite,
)
from app.domains.projects.enums import EngineeringIndustry
from app.integrations.llm.prompts import CURRENT, get_prompt
from app.integrations.llm.prompts.chapter import (
    CHAPTER_SINGLE_REQUEST_CHAR_CAP,
    assert_single_request_target,
    chapter_max_tokens_for_chars,
    format_contract_from_write_meta,
    render_chapter_rewrite,
    render_chapter_text_transform,
    render_chapter_write,
    render_chapter_write_assist,
    resolve_table_policy,
    target_char_bounds,
)
from app.integrations.llm.prompts.industry import format_industry_profile_text
from app.integrations.llm.prompts.outline import render_outline_ai_edit


def test_extract_protected_facts_covers_road_standards_and_duration() -> None:
    """道路主场景标准号与工期须命中，避免重写硬事实保护静默失效。"""
    facts = extract_protected_facts(
        "依据 JTG 3432-2024、JTG/T 3610-2019 与 CJJ 1-2008，工期 120天、36个月。"
        "设置检测点 2座，巡检 5次，响应时限三个工作日。"
    )
    joined = " ".join(sorted(facts))
    assert "JTG 3432-2024" in joined
    assert "JTG/T 3610-2019" in joined
    assert "CJJ 1-2008" in joined
    assert "120天" in joined
    assert "36个月" in joined
    assert "2座" in joined
    assert "5次" in joined
    assert "三个工作日" in joined


def test_validate_chapter_markdown_bare_leading_title() -> None:
    title = "质量保障措施"
    bare = validate_chapter_markdown(
        f"{title}\n\n拟按计划开展巡检与记录。",
        title=title,
        target_words=10,
    )
    assert bare.status == "failed"
    assert "leading_heading_eq_title" in bare.flags


def test_format_chapter_context_compact_skips_hard_facts() -> None:
    from app.domains.plan.chapter_context import format_chapter_context_compact

    pack = {"hard_facts": "工期 120天", "requirements": "须旁站"}
    assert "硬事实" in format_chapter_context_compact(pack)
    skipped = format_chapter_context_compact(pack, include_hard_facts=False)
    assert "硬事实" not in skipped
    assert "相关需求" in skipped


def test_current_versions_after_slice_e() -> None:
    assert CURRENT["chapter.write"] == "v7"
    assert CURRENT["chapter.rewrite"] == "v6"
    assert CURRENT["chapter.write_assist"] == "v2"
    assert CURRENT["chapter.text_transform"] == "v3"
    assert CURRENT["chapter.image_keywords"] == "v2"
    assert CURRENT["knowledge.enrich"] == "v2"
    assert CURRENT["outline.ai_edit"] == "v2"
    # 上一版仍可解析（Job 回放）
    assert get_prompt("chapter.write", "v5").version == "v5"
    assert get_prompt("chapter.write", "v4").version == "v4"
    assert get_prompt("chapter.rewrite", "v4").version == "v4"
    assert get_prompt("chapter.rewrite", "v3").version == "v3"


def test_seven_industry_profiles_in_chapter_write() -> None:
    for industry in EngineeringIndustry:
        rendered = render_chapter_write(
            chapter_path="第一章 / 质量",
            chapter_title="质量保障",
            plan_excerpt="规划",
            tender_context="招文",
            score_items="评分",
            knowledge_context="知识",
            format_contract=format_contract_from_write_meta({"paragraph_mode": "plain"}),
            target_chars_min=900,
            target_chars_max=1100,
            target_chars_hard_max=1200,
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
        assert profile.split("\n")[0][:16] in system
        assert rendered.version == "v7"
        assert rendered.temperature == 0.35
        # 跨行业禁词：非养护 system 不应注入养护专属 Profile 长句
        if industry != EngineeringIndustry.ROAD_MAINTENANCE:
            assert "日常巡查、病害识别" not in system


def test_format_contract_table_chart_image() -> None:
    text = format_contract_from_write_meta(
        {
            "paragraph_mode": "titled",
            "writing_style": "practical",
            "table": True,
            "chart": True,
            "image": True,
        }
    )
    assert "paragraph_mode=titled" in text
    assert "writing_style=practical" in text
    assert "table=true" in text
    assert "【图表建议" in text
    assert "【配图建议" in text
    off = format_contract_from_write_meta({"table": False, "chart": False, "image": False})
    assert "table=false" in off
    assert "chart=false" in off
    # 缺省 / auto → table=auto 且允许表格
    auto_empty = format_contract_from_write_meta({})
    assert "table=auto" in auto_empty
    assert resolve_table_policy({})[1] is True
    assert resolve_table_policy({"table": "auto"}) == (
        resolve_table_policy({})[0],
        True,
    )
    assert resolve_table_policy({"table": False})[1] is False
    assert resolve_table_policy({"table": True})[1] is True
    assert "table=false" in resolve_table_policy({"table": "off"})[0]
    assert "table=true" in resolve_table_policy({"table": "on"})[0]


def test_chapter_write_v7_appellation_drops_write_settings_fence() -> None:
    rendered = render_chapter_write(
        chapter_path="第一章 / 质量",
        chapter_title="质量保障",
        plan_excerpt="规划",
        tender_context="招文",
        score_items="评分",
        write_settings="段落=普通；表格=开",
        format_contract=format_contract_from_write_meta({}),
        appellation="监理机构",
    )
    system = rendered.messages[0].content
    user = rendered.messages[1].content
    assert rendered.version == "v7"
    assert "监理机构" in system
    assert "行文规则" in system
    assert "## 写作设置" not in user
    assert "write_settings" not in user
    assert "<write_settings>" not in user


def test_target_bounds_and_single_request_cap() -> None:
    lo, hi, hard = target_char_bounds(1000)
    assert (lo, hi, hard) == (900, 1100, 1300)  # hard=max(1.2×, +300)
    lo2, hi2, hard2 = target_char_bounds(1200)
    assert (lo2, hi2, hard2) == (1080, 1320, 1500)
    tokens = chapter_max_tokens_for_chars(1100)
    assert tokens == min(8192, max(900, int(1100 * 1.3) + 256))
    with pytest.raises(ValueError, match="单次上限"):
        assert_single_request_target(CHAPTER_SINGLE_REQUEST_CHAR_CAP + 1)


def test_score_item_for_tech_body_filters_proof_material() -> None:
    """项目总监能力等证书/业绩细则不进技术方案正文响应。"""
    from app.domains.outline.chapter_titles import score_item_for_tech_body

    proof = {
        "id": "8415ccb23ba2",
        "name": "项目总监能力",
        "detail": "需提供相关有效证书复印件等证明材料；业绩须提供合同关键页复印件加盖公章。",
    }
    scheme = {
        "id": "safe1",
        "name": "安全控制",
        "detail": "针对占道施工、高处作业制定旁站与巡视措施并形成核验记录。",
    }
    assert score_item_for_tech_body(proof) is False
    assert score_item_for_tech_body(scheme) is True


def test_finish_reason_length_blocks_publish() -> None:
    body = "拟按计划开展巡检与记录。" * 20
    failed = validate_chapter_markdown(
        body, title="质量保障", target_words=100, finish_reason="length"
    )
    assert failed.status == "failed"
    assert "finish_reason_length" in failed.flags


def test_validate_chapter_markdown_title_and_table() -> None:
    title = "质量保障措施"
    bad = validate_chapter_markdown(
        f"# {title}\n\n正文。",
        title=title,
        target_words=10,
    )
    assert bad.status == "failed"
    assert "leading_heading_eq_title" in bad.flags or "forbidden_h1_or_h2" in bad.flags

    table_ok = validate_chapter_markdown(
        "| 项 | 值 |\n| --- | --- |\n| a | b |\n\n拟按计划执行。",
        title=title,
        allow_table=True,
    )
    assert table_ok.status in ("pass", "warning")

    mermaid = validate_chapter_markdown(
        "```mermaid\ngraph TD\nA-->B\n```",
        title=title,
    )
    assert mermaid.status == "failed"
    assert "unsupported_mermaid" in mermaid.flags


def test_rewrite_protected_facts() -> None:
    prior = "本项目编号 X-2024-01，预算 120 万元，执行 GB/T 19001。"
    lost = validate_chapter_rewrite(
        "拟加强管理，提升质量。",
        prior_content=prior,
        title="质量",
    )
    assert "protected_facts_lost" in lost.flags
    kept = validate_chapter_rewrite(
        "本项目编号 X-2024-01，预算 120 万元，执行 GB/T 19001。拟完善记录。",
        prior_content=prior,
        title="质量",
    )
    assert "protected_facts_lost" not in kept.flags


def test_write_assist_and_text_transform_render() -> None:
    assist = render_chapter_write_assist(
        field="direction",
        chapter_path="一 / 质量",
        score_items="评分A",
        plan_excerpt="规划切片",
        biz_type="道路养护",
    )
    assert assist.version == "v2"
    assert assist.max_tokens == 700
    assert "道路设施运营养护" in assist.messages[0].content

    expand = render_chapter_text_transform(
        action="expand",
        chapter_meta="质量",
        selected_text="建立巡检制度。",
        biz_type="道路养护",
    )
    assert "行业角色" in expand.messages[0].content or "运营养护" in expand.messages[0].content

    shrink = render_chapter_text_transform(
        action="shrink",
        chapter_meta="质量",
        selected_text="建立巡检制度。",
        biz_type="道路养护",
    )
    # shrink 行业中立：不注入完整 Profile
    assert "日常巡查、病害识别" not in shrink.messages[0].content


def test_outline_ai_edit_injects_industry() -> None:
    rendered = render_outline_ai_edit(
        action="expand",
        outline_scope="第一章\n  第一节",
        count=3,
        max_depth=2,
        biz_type="监理检测",
        biz_subtype="监理",
    )
    assert rendered.version == "v2"
    assert rendered.key == "outline.ai_edit"
    assert "当前动作：expand" in rendered.messages[0].content
    assert "恰好 3 个" in rendered.messages[0].content
    assert "监理" in rendered.messages[0].content
