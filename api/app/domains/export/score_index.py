"""导出用：评分项与目录 score_refs 反向索引。"""

from __future__ import annotations

import json
from typing import Any

from app.domains.outline.chapter_titles import is_scheme_score_name
from app.domains.parse.score_items import (
    has_usable_scores,
    normalize_score_items,
    resolve_scores_by_refs,
)


def outline_bookmark_name(node_id: str) -> str:
    """Word 书签≤40 字符且仅字母数字下划线；去掉 UUID 连字符使 outline_+32hex=40。"""
    safe = "".join(ch for ch in str(node_id) if ch.isalnum() or ch == "_")
    return f"outline_{safe}"[:40]


def _format_points(points: Any) -> str:
    if points is None or points == "":
        return ""
    return f"{points}"


def _pick_response_chapters(
    mappings: list[tuple[int, str, str]],
) -> tuple[str, str | None]:
    """响应章节只保留最高级（level 最小）节点，避免子孙标题串成一长列。"""
    if not mappings:
        return "（未映射）", None
    min_level = min(level for level, _nid, _title in mappings)
    tops = [(nid, title) for level, nid, title in mappings if level == min_level]
    chapters = "；".join(title for _nid, title in tops)
    bookmark = outline_bookmark_name(tops[0][0]) if tops[0][0] else None
    return chapters, bookmark


def build_score_index_rows(
    raw_scores: Any,
    flat_outline: list[Any],
    *,
    load_score_refs,
) -> list[dict[str, str | None]]:
    """按评分项列出响应章节；无可用评分时返回空列表。

    每行：name, points, chapters, bookmark（首个最高级映射节点书签名，供 PAGEREF）。
    材料/资信类未映射时归「商务文件」，不显示「未映射」。
    """
    if not has_usable_scores(raw_scores):
        return []

    items = normalize_score_items(raw_scores)
    # score_item_id -> [(level, node_id, title), ...] 保持目录顺序
    by_score: dict[str, list[tuple[int, str, str]]] = {str(it["id"]): [] for it in items}

    for node in flat_outline:
        refs = load_score_refs(getattr(node, "score_refs_json", None))
        if not refs:
            continue
        matched = resolve_scores_by_refs(raw_scores, refs)
        node_id = str(getattr(node, "id", "") or "")
        title = str(getattr(node, "title", "") or "").strip() or "未命名"
        level = int(getattr(node, "level", 1) or 1)
        for hit in matched:
            sid = str(hit["id"])
            if sid in by_score:
                by_score[sid].append((level, node_id, title))

    rows: list[dict[str, str | None]] = []
    for item in items:
        sid = str(item["id"])
        name = str(item.get("name") or "未命名评分项")
        mappings = by_score.get(sid) or []
        if mappings:
            chapters, bookmark = _pick_response_chapters(mappings)
        elif is_scheme_score_name(name):
            chapters, bookmark = "（未映射）", None
        else:
            # 价格/证书/业绩/人员/车辆等材料项：归入商务文件
            chapters, bookmark = "商务文件", None
        rows.append(
            {
                "name": name,
                "points": _format_points(item.get("points")),
                "chapters": chapters,
                "bookmark": bookmark,
            }
        )
    return rows


def load_scores_from_parse_row(parse_row: Any) -> Any:
    """从 ParseResult 行解析 scores_json。"""
    if parse_row is None:
        return []
    raw = getattr(parse_row, "scores_json", None) or "[]"
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return []
