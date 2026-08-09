"""工程标 ChapterContextPack：角色 / 工作对象 / 规划节匹配。"""

from __future__ import annotations

from app.domains.parse.procurement_scope import normalize_requirement_item
from app.domains.plan.chapter_context import (
    _filter_overlapping_scores,
    extract_plan_sections,
    infer_project_role,
    infer_work_object,
    match_plan_section,
    role_from_project_biz,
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


def test_role_order_construction_over_yanghu_in_title() -> None:
    """「养护工程施工招标」应判施工，不得锁成养护。"""
    assert (
        infer_project_role(project_title="某某道路养护工程施工招标项目") == "施工"
    )


def test_role_order_testing_before_yanghu() -> None:
    """「道路养护质量检测」应判检测，不得锁成养护。"""
    assert infer_project_role(project_title="道路养护质量检测服务项目") == "检测"


def test_role_from_confirmed_project_biz() -> None:
    assert role_from_project_biz("道路养护") == "养护"
    assert role_from_project_biz("监理检测", "检测") == "检测"
    assert role_from_project_biz("道路工程") == "施工"
    assert role_from_project_biz("其他") is None
    assert role_from_project_biz("工程") is None  # 历史待确认


def test_work_object_prefers_physical_over_scheme_title() -> None:
    assert infer_work_object("路面养护专项方案") == "路面"
    assert infer_work_object("桥梁维修方案") == "桥梁"
    assert infer_work_object("设备配置方案") == "设备"
    assert infer_work_object("投标文件编制方案") == "文件成果"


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


def test_score_filter_empty_when_no_overlap() -> None:
    """章名与评分无重叠时返回空，不得注入前几条无关评分。"""
    scores = [
        {"id": "s1", "name": "投标报价得分", "detail": "报价得分计算", "points": 30},
        {"id": "s2", "name": "企业业绩", "detail": "近三年同类业绩", "points": 10},
        {"id": "s3", "name": "人员配备", "detail": "项目经理资质", "points": 10},
        {"id": "s4", "name": "售后服务", "detail": "质保响应", "points": 5},
    ]
    assert (
        _filter_overlapping_scores(
            scores, chapter_title="桥梁伸缩缝旁站要点", work_object="桥梁"
        )
        == ""
    )


def test_score_filter_matches_synonym_and_overlap() -> None:
    """同义词/重叠可命中相关评分。"""
    scores = [
        {"id": "s1", "name": "成本控制措施", "detail": "造价与成本管理", "points": 8},
        {"id": "s2", "name": "企业业绩", "detail": "近三年同类业绩", "points": 10},
    ]
    text = _filter_overlapping_scores(
        scores, chapter_title="工程造价管理", work_object="其他"
    )
    assert "成本控制" in text or "造价" in text
    assert "企业业绩" not in text
