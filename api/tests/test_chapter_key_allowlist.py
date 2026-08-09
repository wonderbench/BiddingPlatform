"""chapter_key allowlist 与 Directions/Outline DTO 最小回归。"""

from __future__ import annotations

import pytest

from app.domains.outline.llm_schemas import DirectionsLlmOutput, OutlineLlmOutput


def test_directions_accepts_legacy_chapter_id_alias() -> None:
    dto = DirectionsLlmOutput.model_validate(
        {
            "items": [
                {"chapter_id": "k1", "title": "第一章", "content": "1. a\n(1) b\n(2) c"},
                {"chapter_key": "k2", "title": "第二章", "content": "1. a\n(1) b\n(2) c"},
            ]
        }
    )
    assert dto.items[0].chapter_key == "k1"
    dto.assert_matches_chapters([("k1", "第一章"), ("k2", "第二章")])
    with pytest.raises(ValueError, match="chapter_key"):
        dto.assert_matches_chapters([("x1", "第一章"), ("k2", "第二章")])


def test_outline_l1_chapter_key_allowlist() -> None:
    dto = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "n1",
                    "parent_key": None,
                    "title": "一、施工组织",
                    "level": 1,
                    "chapter_key": "ck-a",
                    "score_refs": [],
                },
                {
                    "node_key": "n2",
                    "parent_key": "n1",
                    "title": "（一）进度",
                    "level": 2,
                    "score_refs": [],
                },
                {
                    "node_key": "n3",
                    "parent_key": None,
                    "title": "二、质量",
                    "level": 1,
                    "chapter_key": "ck-b",
                    "score_refs": [],
                },
            ]
        }
    )
    dto.assert_l1_chapter_keys({"ck-a", "ck-b"})
    with pytest.raises(ValueError, match="chapter_key"):
        dto.assert_l1_chapter_keys({"ck-a", "ck-x"})
    bad = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "n1",
                    "parent_key": None,
                    "title": "一、施工组织",
                    "level": 1,
                    "score_refs": [],
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="缺少 chapter_key"):
        bad.assert_l1_chapter_keys({"ck-a"})
