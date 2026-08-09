"""工程标 ChapterContextPack：角色 / 工作对象 / 规划节匹配。"""

from __future__ import annotations

from app.domains.parse.procurement_scope import normalize_requirement_item
from app.domains.plan.chapter_context import (
    extract_plan_sections,
    infer_project_role,
    infer_work_object,
    match_plan_section,
)


def test_supervisor_role_not_flipped_by_review_construction_org() -> None:
    """项目为监理服务时，工作项「审查施工组织设计」不得把角色翻成施工。"""
    role = infer_project_role(
        project_title="某某公路工程监理服务采购项目",
        overview={
            "summary": "对本工程实施施工监理服务。",
            "procurement_scope": {
                "summary": "监理范围含施工过程控制",
                "items": [
                    {
                        "title": "审查施工组织设计",
                        "detail": "审查承包人施工组织设计并提出意见",
                        "category": "task",
                    }
                ],
            },
        },
        md_excerpt="投标人须具备公路工程监理资质。工作内容包括审查施工组织设计。",
        evidence_regions=[
            {
                "key": "announcement",
                "label": "招标公告",
                "text": "项目名称：某某公路工程监理服务。投标人应具备监理资质。",
            },
            {
                "key": "procurement",
                "label": "采购需求",
                "text": "1. 审查施工组织设计\n2. 旁站关键工序",
            },
        ],
    )
    assert role == "监理"

    wo = infer_work_object("审查施工组织设计", "审查承包人施工组织设计")
    assert wo in ("组织设计", "文件成果")

    item = normalize_requirement_item(
        {"title": "审查施工组织设计", "kind": "work_task"}
    )
    assert item is not None
    assert item["subject_type"] == "services"
    assert item["work_object"] in ("组织设计", "文件成果")


def test_match_plan_section_finds_later_chapter_not_head() -> None:
    """匹配后文章节正文，不得默认回退全文前 2000 字。"""
    early = "前期总体认知内容。" * 80  # 拉长文首，超过常见 2000 截断习惯
    later = "本章专门讲述桥梁旁站与验收要点，含伸缩缝与支座。"
    plan_md = (
        "# 项目规划\n\n"
        f"## 一、项目总体认知与响应\n\n{early}\n\n"
        "## 二、桥梁工程监理要点\n\n"
        f"{later}\n\n"
        "## 三、组织与职责\n\n职责分工说明。\n"
    )
    sections = extract_plan_sections(plan_md)
    assert len(sections) >= 3

    body = match_plan_section(sections, "桥梁工程监理")
    assert later in body
    assert early[:40] not in body

    # 无命中时返回空，绝不塞 plan[:2000]
    assert match_plan_section(sections, "完全无关的太空材料采购") == ""
    assert plan_md[:2000] != body
