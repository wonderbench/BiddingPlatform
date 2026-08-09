"""评分项归一化：兼容手工 blob、启发式与 LLM 抽取结果。

统一形状供规划/目录/撰写上下文使用，避免前端 `{text}` 被静默丢弃。
"""

from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

# 对外稳定字段；未知键忽略
SCORE_KEYS = (
    "id",
    "name",
    "points",
    "detail",
    "source",
    "confidence",
    "section",
    "category",  # quote|business|tech|other；目录派生用 tech
    "evidence",  # 可选原文证据，≤120
)


def _short_id() -> str:
    return uuid4().hex[:12]


def _as_points(value: Any) -> float | str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if m:
        num = m.group(1)
        return float(num) if "." in num else int(num)
    return text


def _name_from_blob(text: str) -> str:
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    # 「第12项 xxx（4分）」取标题段
    m = re.match(r"^(.{2,80?}?)(?:[（(]\s*\d+\s*分\s*[）)]|[：:].*)?$", first)
    if m:
        return m.group(1).strip()[:120]
    return first[:120] or "未命名评分项"


def normalize_score_item(raw: Any, *, default_source: str = "manual") -> dict[str, Any] | None:
    """将任意单项转为 ScoreItem dict；无法识别则返回 None。"""
    if raw is None:
        return None

    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        pts_m = re.search(r"[（(]\s*(\d+(?:\.\d+)?)\s*分", text)
        return {
            "id": _short_id(),
            "name": _name_from_blob(text),
            "points": _as_points(pts_m.group(1) if pts_m else None),
            "detail": text,
            "source": default_source,
            "confidence": None,
            "section": None,
            "category": None,
        }

    if not isinstance(raw, dict):
        return None

    name = str(raw.get("name") or raw.get("title") or "").strip()
    detail = str(raw.get("detail") or raw.get("text") or "").strip()
    # 兼容旧前端整段 blob：仅有 text
    if not name and detail:
        name = _name_from_blob(detail)
    if not name and not detail:
        return None

    item_id = str(raw.get("id") or "").strip() or _short_id()
    points = _as_points(raw.get("points") if "points" in raw else raw.get("score"))
    if points is None and detail:
        m = re.search(r"[（(]\s*(\d+(?:\.\d+)?)\s*分", detail)
        if m:
            points = _as_points(m.group(1))

    source = str(raw.get("source") or default_source).strip() or default_source
    confidence = raw.get("confidence")
    if confidence is not None:
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = None

    category = str(raw.get("category") or "").strip().lower() or None
    if category and category not in ("quote", "business", "tech", "other", "veto"):
        category = "other"

    evidence = raw.get("evidence")
    if evidence is not None:
        evidence = str(evidence).strip()[:120] or None

    return {
        "id": item_id[:36],
        "name": (name or "未命名评分项")[:200],
        "points": points,
        "detail": detail,
        "source": source[:32],
        "confidence": confidence,
        "section": (str(raw.get("section") or "").strip() or None),
        "category": category,
        "evidence": evidence,
    }


def normalize_score_items(raw: Any, *, default_source: str = "manual") -> list[dict[str, Any]]:
    """列表或单对象 → ScoreItem 列表；空输入返回 []。"""
    if raw is None:
        return []
    if isinstance(raw, dict):
        # 偶发整表包一层
        if "items" in raw and isinstance(raw["items"], list):
            raw = raw["items"]
        else:
            one = normalize_score_item(raw, default_source=default_source)
            return [one] if one else []
    if not isinstance(raw, list):
        one = normalize_score_item(raw, default_source=default_source)
        return [one] if one else []

    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for entry in raw:
        item = normalize_score_item(entry, default_source=default_source)
        if item is None:
            continue
        # 保证同批 id 唯一，便于目录 score_refs
        if item["id"] in seen_ids:
            item["id"] = _short_id()
        seen_ids.add(item["id"])
        out.append(item)
    return out


def has_usable_scores(raw: Any) -> bool:
    """是否存在至少一条可用于映射的评分项（有 name）。"""
    return any(bool(x.get("name")) for x in normalize_score_items(raw))


def format_scores_for_prompt(
    raw: Any,
    *,
    limit: int = 30,
    with_ids: bool = True,
    detail_limit: int = 400,
) -> str:
    """拼装注入 LLM 的编号评分清单。"""
    items = normalize_score_items(raw)[:limit]
    if not items:
        return ""
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        pts = item.get("points")
        pts_s = f"（{pts}分）" if pts is not None and pts != "" else ""
        head = f"{idx}. [{item['id']}] {item['name']}{pts_s}" if with_ids else f"{idx}. {item['name']}{pts_s}"
        lines.append(head)
        detail = str(item.get("detail") or "").strip()
        if detail and detail != item["name"] and detail_limit > 0:
            # 细则过长时截断，避免撑爆上下文（规划生成宜更短以降低首包延迟）
            clipped = detail if len(detail) <= detail_limit else detail[:detail_limit] + "…"
            lines.append(f"   细则：{clipped}")
    return "\n".join(lines)


def resolve_scores_by_refs(raw: Any, refs: list[str] | None) -> list[dict[str, Any]]:
    """按 score_refs（id 或名称）取出对应评分项。"""
    items = normalize_score_items(raw)
    if not refs:
        return []
    by_id = {str(x["id"]): x for x in items}
    by_name = {str(x["name"]): x for x in items}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ref in refs:
        key = str(ref).strip()
        if not key:
            continue
        hit = by_id.get(key) or by_name.get(key)
        if hit is None:
            # 允许 "1" 这类序号引用
            if key.isdigit():
                i = int(key) - 1
                if 0 <= i < len(items):
                    hit = items[i]
        if hit is None or hit["id"] in seen:
            continue
        seen.add(hit["id"])
        out.append(hit)
    return out
