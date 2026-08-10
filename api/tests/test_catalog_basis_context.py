"""目录依据模式：上下文拼装与提示词分支（零 LLM）。"""

from __future__ import annotations

from app.domains.plan.context import (
    extract_hard_facts,
    format_catalog_block,
    format_hard_facts_block,
    outline_system_prompt,
    outline_user_prompt,
    plan_system_prompt,
    plan_user_prompt,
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
    # v1 helper 仍保留模式分支；CURRENT v2 由 renderer 注入行业
    score_sys = outline_system_prompt("score", max_level=5)
    tech_sys = outline_system_prompt("tech_dir", max_level=4)
    assert "以评分项为骨架" in score_sys
    assert "目录模板要求" in tech_sys
    assert "不要抛开目录依据" in tech_sys

    from app.integrations.llm.prompts.outline import render_outline_generate

    rendered = render_outline_generate(
        catalog_basis="目录依据模式：按已有目录生成\n- 章A\n- 章B",
        directions="（无）",
        plan_excerpt="规划",
        score_catalog="评分",
        hard_facts="事实",
        basis_mode="existing",
        chapter_count=2,
        biz_type="道路工程",
    )
    assert rendered.version == "v2"
    assert "node_key" in rendered.messages[0].content
    assert "道路新建" in rendered.messages[0].content
    assert "目录依据" in rendered.messages[1].content


def test_outline_user_prompt_includes_catalog_prefs() -> None:
    plan = "# 总体安排\n正文\n# 质量控制\n措施"
    user = outline_user_prompt(
        plan_text=plan,
        parse_ctx="ctx",
        basis_mode="score",
        catalog_style="拆解型",
        catalog_level=5,
        chapter_depths={"0": 5, "1": 3},
        catalog_chapters=["针对本项目的养护维修工作总体的了解程度", "质量控制制度及保障措施"],
    )
    assert "风格「拆解」" in user
    assert "优势导向" in user
    assert "全局目标层级约 5 级" in user
    assert "第1章 针对本项目的养护维修工作总体的了解程度→5级" in user
    assert "第2章 质量控制制度及保障措施→3级" in user
    assert "规划方案" not in user.split("写作规划：")[0]


def test_extract_plan_chapter_titles_skips_doc_title() -> None:
    from app.domains.plan.context import extract_plan_chapter_titles

    md = (
        "# 2026年黄埭镇道路养护服务项目规划方案（第一标段：黄埭片区）\n"
        "## 一、项目总体认知与响应\n"
        "## 二、项目总体安排与实施路径\n"
    )
    titles = extract_plan_chapter_titles(md)
    assert titles[0].startswith("一、项目总体")
    assert "规划方案" not in titles[0]


def test_extract_hard_facts_from_huangdai_like_summary() -> None:
    summary = """# 工程概况

## 一、项目概况

1. 项目名称：2026年黄埭镇道路养护服务
2. 采购编号：JSZC-320507-WYJS-G2026-0006
3. 服务期限：自合同签订之日起1年。
4. 为应急考虑，投标人需在距离本项目作业范围内方圆5公里以内设立应急中转站。
"""
    boq = "第一标段黄埭片区养护里程约 67.118km，含道路人行道桥梁排水。"
    facts = extract_hard_facts(
        title="2026年黄埭镇道路养护服务",
        summary=summary,
        lot_label="第一标段（黄埭片区）",
        lot_budget="2918513.52",
        boq_excerpt="运距：5km 废弃土方",
        mileage_scan=summary + "\n" + boq,
        md_excerpt="执行 CJJ36-2016《城镇道路养护技术规范》。",
    )
    joined = "\n".join(facts)
    assert "JSZC-320507-WYJS-G2026-0006" in joined
    assert "2918513.52" in joined
    assert "67.118" in joined
    assert "5km" not in joined  # 排除方圆5公里
    assert "CJJ36-2016" in joined
    block = format_hard_facts_block(facts)
    assert "硬指标摘录" in block
    assert "JSZC" in block
    chapter_block = format_hard_facts_block(facts, purpose="chapter")
    assert "硬指标摘录" in chapter_block
    assert "项目总体认知与响应" not in chapter_block
    assert "JSZC" in chapter_block


def test_plan_prompts_are_scheme_not_score_table() -> None:
    sys = plan_system_prompt()
    assert "项目规划方案" in sys
    assert "总体认知与响应" in sys
    assert "宽表" in sys
    assert "本章建议" in sys  # 明确禁止口吻
    assert "写作思路" in sys
    # §12.2：公共基础 Prompt 不含任何单行业专属正文
    for banned in (
        "道路养护",
        "片区/路段",
        "井盖",
        "皮卡",
        "应急中转站",
        "日常巡查、病害识别",
        "监理规划与细则",
    ):
        assert banned not in sys, banned
    # renderer 按 biz_type 注入且只注入一次
    from app.integrations.llm.prompts.plan import render_plan_generate

    road = render_plan_generate(
        user_content="硬指标摘录：\n- 项目编号：X-1",
        biz_type="道路养护",
    )
    bridge = render_plan_generate(
        user_content="硬指标摘录：\n- 项目编号：X-1",
        biz_type="桥梁隧道",
    )
    assert "道路设施运营养护" in road.messages[0].content
    assert road.messages[0].content.count("道路设施运营养护") == 1
    assert "道路设施运营养护" not in bridge.messages[0].content
    assert "桥梁隧道工程技术标专家" in bridge.messages[0].content
    user = plan_user_prompt("硬指标摘录：\n- 项目编号：X-1")
    assert "项目规划方案" in user
    assert "硬指标摘录" in user
