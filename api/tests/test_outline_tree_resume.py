"""目录草稿分批恢复：重试时跳过已覆盖一级章。"""

from __future__ import annotations

from app.domains.outline.handlers import (
    _draft_nodes_as_merged_raw,
    _filter_merged_raw_for_l1_titles,
    _l1_titles_from_merged_raw,
    _outline_drafts_cover_chapters,
)


def test_outline_draft_cover_and_filter() -> None:
    drafts = [
        {
            "id": "a",
            "node_key": "a",
            "title": "第一章",
            "level": 1,
            "parent_id": None,
            "chapter_key": "k1",
            "score_refs": [],
        },
        {
            "id": "a1",
            "node_key": "a1",
            "title": "1.1",
            "level": 2,
            "parent_id": "a",
            "parent_key": "a",
            "score_refs": [],
        },
        {
            "id": "b",
            "node_key": "b",
            "title": "第二章",
            "level": 1,
            "parent_id": None,
            "chapter_key": "k2",
            "score_refs": [],
        },
        {
            "id": "b1",
            "node_key": "b1",
            "title": "2.1",
            "level": 2,
            "parent_key": "b",
            "score_refs": [],
        },
    ]
    merged = _draft_nodes_as_merged_raw(drafts)
    assert _l1_titles_from_merged_raw(merged) == {"第一章", "第二章"}
    assert _outline_drafts_cover_chapters(drafts, ["第一章", "第二章"])
    assert not _outline_drafts_cover_chapters(drafts, ["第一章", "第二章", "第三章"])

    only_a = _filter_merged_raw_for_l1_titles(merged, {"第一章"})
    titles = [n["title"] for n in only_a]
    assert titles == ["第一章", "1.1"]
    assert all(n["title"] != "第二章" for n in only_a)
