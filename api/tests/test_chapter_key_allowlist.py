"""chapter_key allowlist 与 Directions/Outline DTO 最小回归。"""

from __future__ import annotations

import pytest

from app.domains.outline.llm_schemas import DirectionsLlmOutput, OutlineLlmOutput
from app.domains.plan.context import format_directions_block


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


def test_outline_l1_chapter_key_ordered_mapping() -> None:
    dto = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "n1",
                    "parent_key": None,
                    "title": "质量控制",
                    "level": 1,
                    "chapter_key": "ck-quality",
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
                    "title": "进度控制",
                    "level": 1,
                    "chapter_key": "ck-progress",
                    "score_refs": [],
                },
            ]
        }
    )
    dto.assert_l1_chapter_keys(
        [("ck-quality", "质量控制"), ("ck-progress", "进度控制")]
    )
    # 集合正确但对调 → 失败
    with pytest.raises(ValueError, match="chapter_key"):
        dto.assert_l1_chapter_keys(
            [("ck-progress", "质量控制"), ("ck-quality", "进度控制")]
        )
    bad = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "n1",
                    "parent_key": None,
                    "title": "质量控制",
                    "level": 1,
                    "score_refs": [],
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="缺少 chapter_key"):
        bad.assert_l1_chapter_keys([("ck-quality", "质量控制")])


def test_keep_expected_l1_subtrees_drops_extra_chapters() -> None:
    """分批场景：模型多吐一级章时裁到本批期望章。"""
    dto = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "a",
                    "parent_key": None,
                    "title": "质量控制",
                    "level": 1,
                    "chapter_key": "ck-quality",
                    "score_refs": [],
                },
                {
                    "node_key": "a1",
                    "parent_key": "a",
                    "title": "抽检",
                    "level": 2,
                    "score_refs": [],
                },
                {
                    "node_key": "b",
                    "parent_key": None,
                    "title": "进度控制",
                    "level": 1,
                    "chapter_key": "ck-progress",
                    "score_refs": [],
                },
                {
                    "node_key": "c",
                    "parent_key": None,
                    "title": "安全管理",
                    "level": 1,
                    "chapter_key": "ck-safety",
                    "score_refs": [],
                },
            ]
        }
    )
    sliced = dto.keep_expected_l1_subtrees([("ck-quality", "质量控制")])
    sliced.assert_l1_chapter_keys([("ck-quality", "质量控制")])
    assert [n.node_key for n in sliced.nodes] == ["a", "a1"]
    assert all(n.chapter_key != "ck-progress" for n in sliced.nodes)


def test_trim_to_max_nodes_drops_deep_leaves() -> None:
    dto = OutlineLlmOutput.model_validate(
        {
            "nodes": [
                {
                    "node_key": "a",
                    "parent_key": None,
                    "title": "章",
                    "level": 1,
                    "chapter_key": "ck-a",
                    "score_refs": [],
                },
                {
                    "node_key": "a1",
                    "parent_key": "a",
                    "title": "节1",
                    "level": 2,
                    "score_refs": [],
                },
                {
                    "node_key": "a1a",
                    "parent_key": "a1",
                    "title": "点1",
                    "level": 3,
                    "score_refs": [],
                },
                {
                    "node_key": "a2",
                    "parent_key": "a",
                    "title": "节2",
                    "level": 2,
                    "score_refs": [],
                },
            ]
        }
    )
    trimmed = dto.trim_to_max_nodes(3)
    assert len(trimmed.nodes) == 3
    assert trimmed.nodes[0].level == 1
    assert all(n.node_key != "a1a" for n in trimmed.nodes)


def test_format_directions_block_includes_chapter_key() -> None:
    block = format_directions_block(
        [("uuid-a", "章A", "方向正文"), ("uuid-b", "章B", "另一方向")]
    )
    assert "chapter_key=uuid-a" in block
    assert "chapter_key=uuid-b" in block
    assert "章A" in block
