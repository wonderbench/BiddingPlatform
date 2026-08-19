"""按一级章分册：切分与级别提升。"""

from __future__ import annotations

from app.domains.export.split import (
    apply_promoted_heading_numbers,
    cn_numeral,
    filter_sections_for_l1,
    promote_outline_levels,
    split_sections_by_l1,
    strip_heading_number_prefix,
)


def test_split_sections_by_l1_keeps_subtrees() -> None:
    sections = [
        (1, "章甲", "甲正文", "a"),
        (2, "节甲1", "甲1", "a1"),
        (3, "条甲1-1", None, "a11"),
        (1, "章乙", None, "b"),
        (2, "节乙1", "乙1", "b1"),
    ]
    parts = split_sections_by_l1(sections)
    assert len(parts) == 2
    assert parts[0][0] == "a" and parts[0][1] == "章甲"
    assert [s[3] for s in parts[0][2]] == ["a", "a1", "a11"]
    assert parts[1][0] == "b"
    assert [s[3] for s in parts[1][2]] == ["b", "b1"]


def test_filter_and_promote_levels() -> None:
    sections = [
        (1, "章甲", "甲", "a"),
        (2, "节", "节文", "a1"),
        (3, "条", None, "a11"),
        (4, "款", "款文", "a111"),
        (1, "章乙", "乙", "b"),
    ]
    sub = filter_sections_for_l1(sections, "a")
    promoted = promote_outline_levels(sub)
    assert [s[0] for s in promoted] == [0, 1, 2, 3]
    assert promoted[0][1] == "章甲"
    assert filter_sections_for_l1(sections, "missing") == []


def test_cn_numeral_and_strip_prefix() -> None:
    assert cn_numeral(1) == "一"
    assert cn_numeral(10) == "十"
    assert cn_numeral(12) == "十二"
    assert cn_numeral(20) == "二十"
    assert strip_heading_number_prefix("（一）检测工作程序") == "检测工作程序"
    assert strip_heading_number_prefix("1. 检测范围界定") == "检测范围界定"
    assert strip_heading_number_prefix("检测范围界定") == "检测范围界定"


def test_apply_promoted_heading_numbers() -> None:
    promoted = promote_outline_levels(
        [
            (1, "一、检测工作的程序与方法", None, "l1"),
            (2, "（一）检测工作程序", None, "l2a"),
            (3, "检测范围界定与各方工作界面划分", None, "l3a"),
            (3, "检测依据梳理与技术标准适用确认", None, "l3b"),
            (2, "（二）检测工作方法", None, "l2b"),
            (3, "现场检测组织", None, "l3c"),
        ]
    )
    numbered = apply_promoted_heading_numbers(promoted)
    titles = [s[1] for s in numbered]
    assert titles[0] == "一、检测工作的程序与方法"
    assert titles[1] == "第一节 检测工作程序"
    assert titles[2] == "一、 检测范围界定与各方工作界面划分"
    assert titles[3] == "二、 检测依据梳理与技术标准适用确认"
    assert titles[4] == "第二节 检测工作方法"
    assert titles[5] == "一、 现场检测组织"
