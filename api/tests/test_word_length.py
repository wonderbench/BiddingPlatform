"""篇幅档位分配（零 LLM）。"""

from app.domains.outline.models import OutlineNode
from app.domains.outline.word_length import (
    DEFAULT_SEGMENT_WORDS,
    FALLBACK_BASIS,
    SEGMENT_WORD_GEARS,
    apply_llm_gear_assignments,
    apply_target_words,
    estimate_pages,
    estimate_total_words,
    leaf_nodes,
    snap_gear,
)


def _node(nid: str, parent: str | None = None, refs: str | None = None) -> OutlineNode:
    return OutlineNode(
        id=nid,
        project_id="p",
        parent_id=parent,
        title=nid,
        level=1 if parent is None else 2,
        target_words=0,
        sort=0,
        score_refs_json=refs,
    )


def test_leaf_nodes_skips_parents() -> None:
    flat = [_node("a"), _node("a1", "a"), _node("b")]
    leaves = leaf_nodes(flat)
    assert [n.id for n in leaves] == ["a1", "b"]


def test_apply_fixed_gear() -> None:
    leaves = [_node("a1"), _node("b1")]
    total = apply_target_words(leaves, mode="fixed", segment_word_count=1400)
    assert total == 2800
    assert all(n.target_words == 1400 for n in leaves)


def test_normalize_snaps_to_step() -> None:
    from app.domains.outline.word_length import normalize_segment_words

    assert normalize_segment_words(350) == 400  # 小档 step 100
    assert normalize_segment_words(1300) == 1400  # 中档 step 200
    # 超过单叶上限钳制到 3600
    assert normalize_segment_words(5550) == 3600
    assert normalize_segment_words(3500) == 3600


def test_snap_gear_nearest() -> None:
    assert snap_gear(2500) == 2700
    assert snap_gear(1000) == 900
    assert snap_gear(0) == 300


def test_apply_smart_by_score_weight_discrete() -> None:
    leaves = [
        _node("a1", refs='["s1"]'),
        _node("b1", refs='["s2"]'),
    ]
    total = apply_target_words(
        leaves,
        mode="smart",
        segment_word_count=None,
        score_points={"s1": 30.0, "s2": 10.0},
    )
    assert total > 0
    assert leaves[0].target_words > leaves[1].target_words
    assert all(n.target_words in SEGMENT_WORD_GEARS for n in leaves)
    assert all(n.word_length_basis == FALLBACK_BASIS for n in leaves)


def test_apply_llm_assignments_and_fallback() -> None:
    leaves = [_node("a1"), _node("b1")]
    total = apply_llm_gear_assignments(
        leaves,
        {"a1": (2650, "评分红线需详述")},
        score_points={},
    )
    assert leaves[0].target_words == 2700
    assert "红线" in (leaves[0].word_length_basis or "")
    assert leaves[1].target_words in SEGMENT_WORD_GEARS
    assert leaves[1].word_length_basis == FALLBACK_BASIS
    assert total == leaves[0].target_words + leaves[1].target_words


def test_estimate_helpers() -> None:
    assert estimate_total_words(leaf_count=4, mode="fixed", segment_word_count=300) == 1200
    assert estimate_total_words(leaf_count=2, mode="smart", segment_word_count=None) == 2 * DEFAULT_SEGMENT_WORDS
    assert estimate_pages(625) == 1
    assert estimate_pages(626) == 2
