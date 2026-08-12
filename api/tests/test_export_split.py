"""按一级章分册：切分与级别提升。"""

from __future__ import annotations

from app.domains.export.split import (
    filter_sections_for_l1,
    promote_outline_levels,
    split_sections_by_l1,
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
