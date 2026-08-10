"""目录篇幅档位：单段字数 → 叶子 target_words（含智能离散档）。"""

from __future__ import annotations

import json

from app.domains.outline.models import OutlineNode

# 与预设弹窗 / 小晓档位表对齐的离散点
SEGMENT_WORD_GEARS: tuple[int, ...] = (
    300,
    600,
    900,
    1200,
    1800,
    2700,
    3600,
    4500,
    5400,
    6300,
    7200,
    8100,
    9000,
    9900,
)

# 智能分配 / LLM / 写章单次上限：UI 与写入口均钳制 ≤3600；表内大档仅兼容旧数据 snap
CHAPTER_LEAF_GEAR_CAP = 3600
SMART_SEGMENT_WORD_GEARS: tuple[int, ...] = tuple(
    g for g in SEGMENT_WORD_GEARS if g <= CHAPTER_LEAF_GEAR_CAP
)

# 固定档区间步进：与单叶写章上限对齐（大稿请拆叶子）
SEGMENT_WORD_BANDS: tuple[tuple[int, int, int], ...] = (
    (300, 900, 100),
    (1200, 3600, 200),
)
DEFAULT_SEGMENT_WORDS = 1200
PAGE_WORDS = 625
FALLBACK_BASIS = "按评分权重自动分配"
GEAR_CAP_BASIS_NOTE = f"智能分配已钳制至单叶上限 {CHAPTER_LEAF_GEAR_CAP}"


def normalize_segment_words(segment_word_count: int | None) -> int:
    """将字数约束到合法区间并按步进对齐（半分向上）；硬钳 ≤CHAPTER_LEAF_GEAR_CAP。"""
    if not segment_word_count or segment_word_count <= 0:
        return DEFAULT_SEGMENT_WORDS
    seg = int(segment_word_count)
    if seg > CHAPTER_LEAF_GEAR_CAP:
        seg = CHAPTER_LEAF_GEAR_CAP
    for lo, hi, step in SEGMENT_WORD_BANDS:
        if lo <= seg <= hi:
            snapped = lo + int((seg - lo + step // 2) // step) * step
            return max(lo, min(hi, snapped))
    return DEFAULT_SEGMENT_WORDS


def snap_gear(words: int | float) -> int:
    """就近落入离散档位表（含 UI 大档）。"""
    w = max(SEGMENT_WORD_GEARS[0], int(round(float(words))))
    return min(SEGMENT_WORD_GEARS, key=lambda g: abs(g - w))


def snap_smart_gear(words: int | float) -> int:
    """智能路径就近落入 ≤3600 的离散档。"""
    w = max(SMART_SEGMENT_WORD_GEARS[0], int(round(float(words))))
    w = min(w, CHAPTER_LEAF_GEAR_CAP)
    return min(SMART_SEGMENT_WORD_GEARS, key=lambda g: abs(g - w))


def clamp_smart_gear(gear: int) -> tuple[int, bool]:
    """将档位钳制到智能上限；返回 (gear, clamped)。"""
    g = int(gear)
    if g > CHAPTER_LEAF_GEAR_CAP:
        return snap_smart_gear(CHAPTER_LEAF_GEAR_CAP), True
    return snap_smart_gear(g), False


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
        # 弹窗弱提示口径；落库后以 Σ target_words 为准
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
        return apply_smart_weight_gears(leaves, score_points=points)

    seg = normalize_segment_words(segment_word_count)
    for node in leaves:
        node.target_words = seg
        node.word_length_basis = None
    return len(leaves) * seg


def draft_smart_weight_gears(
    leaves: list[OutlineNode],
    *,
    score_points: dict[str, float],
) -> dict[str, tuple[int, str]]:
    """纯计算：权重离散档 → {node_id: (gear, basis)}，不写 ORM。"""
    weights = [_score_weight(n, score_points) for n in leaves]
    wsum = sum(weights) or float(len(leaves))
    budget = len(leaves) * DEFAULT_SEGMENT_WORDS
    out: dict[str, tuple[int, str]] = {}
    for i, node in enumerate(leaves):
        raw = budget * (weights[i] / wsum)
        gear, clamped = clamp_smart_gear(int(round(raw)))
        basis = GEAR_CAP_BASIS_NOTE if clamped else FALLBACK_BASIS
        out[node.id] = (gear, basis)
    return out


def draft_llm_gear_assignments(
    leaves: list[OutlineNode],
    assignments: dict[str, tuple[int, str]],
    *,
    score_points: dict[str, float] | None = None,
) -> dict[str, tuple[int, str]]:
    """纯计算：LLM 选档 + 缺叶权重兜底，不写 ORM。"""
    out: dict[str, tuple[int, str]] = {}
    by_id = {n.id: n for n in leaves}
    for nid, (gear, basis) in assignments.items():
        if nid not in by_id:
            continue
        clamped_gear, clamped = clamp_smart_gear(int(gear))
        text = (basis or "").strip()
        if clamped:
            note = GEAR_CAP_BASIS_NOTE
            text = f"{text}；{note}" if text else note
        out[nid] = (clamped_gear, (text[:500] if text else FALLBACK_BASIS))
    missing = [n for n in leaves if n.id not in out]
    if missing:
        out.update(draft_smart_weight_gears(missing, score_points=score_points or {}))
    return out


def apply_draft_word_allocations(
    leaves: list[OutlineNode],
    draft: dict[str, tuple[int, str]],
) -> int:
    """将 draft 写入叶节点 target_words / basis。"""
    for node in leaves:
        pair = draft.get(node.id)
        if pair is None:
            continue
        gear, basis = pair
        node.target_words = int(gear)
        node.word_length_basis = (basis or FALLBACK_BASIS)[:500]
    return sum(int(n.target_words or 0) for n in leaves)


def apply_smart_weight_gears(
    leaves: list[OutlineNode],
    *,
    score_points: dict[str, float],
) -> int:
    """零 LLM 降级：权重比例 × 默认预算 → 离散档（≤3600）；basis 用固定短句。"""
    draft = draft_smart_weight_gears(leaves, score_points=score_points)
    return apply_draft_word_allocations(leaves, draft)


def apply_llm_gear_assignments(
    leaves: list[OutlineNode],
    assignments: dict[str, tuple[int, str]],
    *,
    score_points: dict[str, float] | None = None,
) -> int:
    """写入 LLM 选档结果（钳制 ≤3600）；缺叶用权重离散档兜底。"""
    draft = draft_llm_gear_assignments(
        leaves, assignments, score_points=score_points
    )
    return apply_draft_word_allocations(leaves, draft)
