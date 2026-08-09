"""规划/目录上下文预算：评分短索引与按优先级装配（§5.4）。"""

from __future__ import annotations

from typing import Any

from app.domains.parse.score_items import normalize_score_items
from app.integrations.llm.prompts.base import ContextBlock, assemble_context_blocks

TRUNCATE_MARKER = "\n…（已按上下文预算截断）"

# 阶段总字符上限
PLAN_CONTEXT_BUDGET = 16_000
DIRECTIONS_CONTEXT_BUDGET = 12_000
OUTLINE_CONTEXT_BUDGET = 16_000

# 短索引自身超过此值时按 section 折叠
SCORE_INDEX_COLLAPSE_CHARS = 6_000


def format_score_short_index(
    raw: Any,
    *,
    limit: int = 500,
    with_ids: bool = True,
) -> str:
    """全评分短索引：id + 名称 + 分值，不带长细则。"""
    items = normalize_score_items(raw)[:limit]
    if not items:
        return ""
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        pts = item.get("points")
        pts_s = f"（{pts}分）" if pts is not None and pts != "" else ""
        if with_ids:
            lines.append(f"{idx}. [{item['id']}] {item['name']}{pts_s}")
        else:
            lines.append(f"{idx}. {item['name']}{pts_s}")
    text = "\n".join(lines)
    if len(text) <= SCORE_INDEX_COLLAPSE_CHARS:
        return text
    # 超长：按 section 分组，只保留组名/总分/强制项摘要
    return _collapse_score_index_by_section(items)


def _collapse_score_index_by_section(items: list[dict[str, Any]]) -> str:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        section = str(item.get("section") or "").strip() or "未分组"
        groups.setdefault(section, []).append(item)
    # 无有效 section 时按原序分批，避免静默丢尾
    if len(groups) == 1 and "未分组" in groups:
        lines = ["评分短索引（超长已分批摘要，coverage 须核对遗漏）："]
        batch_size = 40
        for bi, start in enumerate(range(0, len(items), batch_size)):
            chunk = items[start : start + batch_size]
            names = "、".join(str(x.get("name") or "")[:20] for x in chunk[:8])
            lines.append(
                f"批次{bi + 1}：共 {len(chunk)} 项（示例：{names}"
                f"{'…' if len(chunk) > 8 else ''}）"
            )
        return "\n".join(lines)

    lines = ["评分短索引（按大项折叠，长文细节另按任务注入）："]
    for section, members in groups.items():
        total_pts = 0.0
        has_pts = False
        for m in members:
            pts = m.get("points")
            if isinstance(pts, (int, float)):
                total_pts += float(pts)
                has_pts = True
        pts_s = f"，合计约 {total_pts:g} 分" if has_pts else ""
        sample = "、".join(str(x.get("name") or "")[:24] for x in members[:5])
        more = f" 等{len(members)}项" if len(members) > 5 else f" 共{len(members)}项"
        lines.append(f"- {section}{pts_s}：{sample}{more}")
    return "\n".join(lines)


def format_priority_score_details(
    raw: Any,
    *,
    limit: int = 12,
    detail_limit: int = 120,
) -> str:
    """高优先级评分细则（规划用）：取分值最高的若干项短细则。"""
    items = normalize_score_items(raw)

    def _pts(it: dict[str, Any]) -> float:
        p = it.get("points")
        try:
            return float(p) if p is not None and p != "" else 0.0
        except (TypeError, ValueError):
            return 0.0

    ranked = sorted(items, key=_pts, reverse=True)[:limit]
    if not ranked:
        return ""
    lines: list[str] = []
    for item in ranked:
        pts = item.get("points")
        pts_s = f"（{pts}分）" if pts is not None and pts != "" else ""
        detail = str(item.get("detail") or "").strip()
        if detail and detail != item["name"] and detail_limit > 0:
            clipped = detail if len(detail) <= detail_limit else detail[:detail_limit] + "…"
            lines.append(f"- [{item['id']}] {item['name']}{pts_s}\n  细则：{clipped}")
        else:
            lines.append(f"- [{item['id']}] {item['name']}{pts_s}")
    return "\n".join(lines)


def assemble_plan_context_parts(
    *,
    hard_facts: str,
    overview: str,
    catalog_basis: str,
    score_index: str,
    priority_score_details: str,
    tender_excerpt: str,
    budget: int = PLAN_CONTEXT_BUDGET,
) -> tuple[dict[str, str], bool]:
    """按优先级装配规划上下文各块；返回 (parts, truncated)。

    优先级：硬事实 → 概况 → 目录依据 → 评分短索引 → 高优先级细则 → 招文摘录。
    """
    blocks = [
        ContextBlock(name="hard_facts", content=hard_facts or "", priority=1),
        ContextBlock(name="overview", content=overview or "", priority=2),
        ContextBlock(name="catalog_basis", content=catalog_basis or "", priority=3),
        ContextBlock(name="score_index", content=score_index or "", priority=4),
        ContextBlock(
            name="priority_score_details",
            content=priority_score_details or "",
            priority=5,
        ),
        ContextBlock(name="tender_excerpt", content=tender_excerpt or "", priority=6),
    ]
    # 分块各自预算按优先级份额，但总体用 assemble 保证总和
    # 这里用「按块顺序填入」并记录每块实际保留文本
    ordered = sorted(blocks, key=lambda b: (b.priority, b.name))
    parts: dict[str, str] = {b.name: "" for b in blocks}
    used = 0
    truncated = False
    for block in ordered:
        content = (block.content or "").strip()
        if not content:
            continue
        remaining = budget - used
        if remaining <= 0:
            truncated = True
            break
        if len(content) <= remaining:
            parts[block.name] = content
            used += len(content)
            continue
        marker = TRUNCATE_MARKER
        keep = max(0, remaining - len(marker))
        parts[block.name] = content[:keep] + marker
        truncated = True
        used = budget
        break
    return parts, truncated


def assemble_named_blocks(
    named: list[tuple[str, str, int]],
    *,
    budget: int,
) -> tuple[dict[str, str], bool]:
    """通用命名块装配；(name, content, priority)。"""
    blocks = [
        ContextBlock(name=name, content=content, priority=priority)
        for name, content, priority in named
    ]
    # 复用与 plan 相同逻辑
    ordered = sorted(blocks, key=lambda b: (b.priority, b.name))
    parts: dict[str, str] = {b.name: "" for b in blocks}
    used = 0
    truncated = False
    for block in ordered:
        content = (block.content or "").strip()
        if not content:
            continue
        remaining = budget - used
        if remaining <= 0:
            truncated = True
            break
        if len(content) <= remaining:
            parts[block.name] = content
            used += len(content)
            continue
        marker = TRUNCATE_MARKER
        keep = max(0, remaining - len(marker))
        parts[block.name] = content[:keep] + marker
        truncated = True
        break
    return parts, truncated


# 供测试断言截断标记一致
__all__ = [
    "DIRECTIONS_CONTEXT_BUDGET",
    "OUTLINE_CONTEXT_BUDGET",
    "PLAN_CONTEXT_BUDGET",
    "SCORE_INDEX_COLLAPSE_CHARS",
    "TRUNCATE_MARKER",
    "assemble_context_blocks",
    "assemble_named_blocks",
    "assemble_plan_context_parts",
    "format_priority_score_details",
    "format_score_short_index",
]
