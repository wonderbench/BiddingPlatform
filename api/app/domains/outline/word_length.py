"""目录篇幅档位：单段字数 → 叶子 target_words。"""

from __future__ import annotations

import json

from app.domains.outline.models import OutlineNode

# 固定档区间步进：小 100 / 中 200 / 大 300（不做会员锁）
SEGMENT_WORD_BANDS: tuple[tuple[int, int, int], ...] = (
    (300, 900, 100),
    (1200, 4500, 200),
    (5400, 9900, 300),
)
DEFAULT_SEGMENT_WORDS = 1200
PAGE_WORDS = 625


def normalize_segment_words(segment_word_count: int | None) -> int:
    """将字数约束到合法区间并按步进对齐（半分向上）。"""
    if not segment_word_count or segment_word_count <= 0:
        return DEFAULT_SEGMENT_WORDS
    seg = int(segment_word_count)
    for lo, hi, step in SEGMENT_WORD_BANDS:
        if lo <= seg <= hi:
            snapped = lo + int((seg - lo + step // 2) // step) * step
            return max(lo, min(hi, snapped))
    return DEFAULT_SEGMENT_WORDS


def leaf_nodes(flat: list[OutlineNode]) -> list[OutlineNode]:
    """无子节点的目录行为正文叶子。"""
    parent_ids = {n.parent_id for n in flat if n.parent_id}
    return [n for n in flat if n.id not in parent_ids]


def estimate_total_words(
    *,
    leaf_count: int,
    mode: str,
    segment_word_count: int | None,
) -> int:
    if leaf_count <= 0:
        return 0
    if mode == "smart":
        # 预估口径与固定默认档一致；落库后按权重可能微调各叶
        return leaf_count * DEFAULT_SEGMENT_WORDS
    seg = segment_word_count if segment_word_count and segment_word_count > 0 else DEFAULT_SEGMENT_WORDS
    return leaf_count * seg


def estimate_pages(total_words: int) -> int:
    if total_words <= 0:
        return 0
    return max(1, (total_words + PAGE_WORDS - 1) // PAGE_WORDS)


def _score_weight(node: OutlineNode, score_points: dict[str, float]) -> float:
    refs: list[str] = []
    raw = node.score_refs_json
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                refs = [str(x) for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            refs = []
    if not refs:
        return 1.0
    total = 0.0
    for rid in refs:
        total += float(score_points.get(rid, 0.0))
    return total if total > 0 else 1.0


def apply_target_words(
    leaves: list[OutlineNode],
    *,
    mode: str,
    segment_word_count: int | None,
    score_points: dict[str, float] | None = None,
) -> int:
    """写入各叶子 target_words，返回预估总字数。"""
    if not leaves:
        return 0
    points = score_points or {}
    if mode == "smart":
        weights = [_score_weight(n, points) for n in leaves]
        wsum = sum(weights) or float(len(leaves))
        budget = len(leaves) * DEFAULT_SEGMENT_WORDS
        assigned = 0
        for i, node in enumerate(leaves):
            if i == len(leaves) - 1:
                words = max(300, budget - assigned)
            else:
                raw = budget * (weights[i] / wsum)
                words = int(round(raw / 100.0) * 100)
                words = max(300, words)
                assigned += words
            node.target_words = words
        return sum(n.target_words for n in leaves)

    seg = normalize_segment_words(segment_word_count)
    for node in leaves:
        node.target_words = seg
    return len(leaves) * seg
