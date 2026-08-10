"""评分 HTML 表：规则拆行 + 四分类 + 分值合计验真。

优先消费 MinerU 保留的 <table>，避免 LLM 整表重抄。
分类：quote / business / tech / other（目录只取 tech）。
"""

from __future__ import annotations

import re
from typing import Any

from lxml import html as lxml_html

_TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)
_POINTS_RE = re.compile(r"(\d+(?:\.\d+)?)")
_TAG_RE = re.compile(r"<[^>]+>")

# 商务客观常见项（业绩/人员/证书类）
_BUSINESS_RE = re.compile(
    r"业绩|总监|项目经理|人员配置|人员配备|职称|注册|资格|类似项目|从业"
)
# 技术方案主观项
_TECH_RE = re.compile(
    r"方案|进度|成本|质量|安全|组织协调|风险|关键点|措施|技术标|服务方案|"
    r"监理服务|控制策略|检测方法"
)
_QUOTE_RE = re.compile(r"报价|投标报价|价格分|价格得分")


def _cell_text(el: Any) -> str:
    text = "".join(el.itertext()) if el is not None else ""
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _strip_md_noise(text: str) -> str:
    return _TAG_RE.sub("", text or "").strip()


def classify_score_row(name: str, detail: str = "", section: str = "") -> str:
    """规则四分类；无法判断时 other（不丢弃）。

    人员/业绩/总监等客观项优先于「方案」字面，避免「人员配置方案」误入 tech。
    """
    blob = f"{section}\n{name}\n{detail}"
    if _QUOTE_RE.search(name) or _QUOTE_RE.search(section):
        return "quote"
    # 商务客观：看名称本身（不用 detail，细则里常夹「检测/方案」干扰）
    if _BUSINESS_RE.search(name):
        return "business"
    if _TECH_RE.search(name) or _TECH_RE.search(section):
        return "tech"
    if "报价" in blob and "分" in blob and len(name) <= 20:
        return "quote"
    return "other"


def _parse_points(cell: str) -> float | None:
    m = _POINTS_RE.search(cell or "")
    if not m:
        return None
    num = m.group(1)
    return float(num) if "." in num else float(int(num))


def _iter_score_tables(markdown_text: str) -> list[str]:
    """仅返回带评分表头语义的 table，避免普通数量表误入。"""
    text = markdown_text or ""
    preferred: list[str] = []
    for m in _TABLE_RE.finditer(text):
        block = m.group(0)
        head = _strip_md_noise(block[:500])
        # 须同时像「评分因素 + 分值」，或明确「详细评审/评分细则」
        has_factor = "评分因素" in head or "评审因素" in head
        has_points_col = "分值" in head or "得分" in head
        has_detail = "评分细则" in head or "评审标准" in head or "详细评审" in head
        if (has_factor and has_points_col) or (has_detail and has_points_col):
            preferred.append(block)
    return preferred


def parse_score_tables(markdown_text: str) -> dict[str, Any]:
    """从 Markdown 内 HTML 表解析评分行。

    返回：
      rows, sum_check, table_count, row_count, accepted
    accepted：表头语义成立且行数≥3，且总分落在合理区间（或明确 ok）。
    """
    rows: list[dict[str, Any]] = []
    tables = _iter_score_tables(markdown_text)
    for table_html in tables:
        try:
            root = lxml_html.fragment_fromstring(
                table_html, create_parent="div"
            )
        except Exception:  # noqa: BLE001
            continue
        section = ""
        for tr in root.xpath(".//tr"):
            cells = tr.xpath("./td|./th")
            if not cells:
                continue
            texts = [_cell_text(c) for c in cells]
            joined = " ".join(texts)
            # 表头 / 分值构成行跳过
            if "评分因素" in joined and "分值" in joined:
                continue
            if "分值构成" in joined or (
                "商务技术部分" in joined and "报价" in joined and len(texts) <= 3
            ):
                continue

            # 常见：合并单元格 → 左侧大类 | 名称 | 分值 | 细则
            if len(texts) >= 4:
                maybe_section, name, pts_cell, detail = (
                    texts[0],
                    texts[1],
                    texts[2],
                    texts[3],
                )
                if maybe_section and len(maybe_section) <= 40:
                    section = maybe_section
                points = _parse_points(pts_cell)
            elif len(texts) == 3:
                name, pts_cell, detail = texts[0], texts[1], texts[2]
                points = _parse_points(pts_cell)
                # 若第二格不是分值，可能是 名称|细则 无分
                if points is None and _parse_points(name) is None:
                    detail = f"{pts_cell} {detail}".strip()
                    pts_cell = ""
            elif len(texts) == 2:
                name, detail = texts[0], texts[1]
                points = _parse_points(name) or _parse_points(detail)
            else:
                continue

            name = (name or "").strip()
            detail = (detail or "").strip()
            # MinerU 跨页拆表：前列全空、仅细则续写 → 并入上一条
            if rows and not name and points is None and detail:
                prev = rows[-1]
                prev["detail"] = f"{prev.get('detail') or ''}{detail}"[:4000]
                continue
            if not name or name in ("评分因素", "分值", "评分细则"):
                continue
            if "分值构成" in name:
                continue
            # 大类行：仅「报价部分（10分）」等
            if _QUOTE_RE.search(name) and points is None:
                points = _parse_points(name)
                if points is not None and not detail:
                    detail = name
            points = points if points is not None else _parse_points(detail[:40])
            if points is None:
                continue

            category = classify_score_row(name, detail, section)
            rows.append(
                {
                    "name": name[:200],
                    "points": points,
                    "detail": (detail or name)[:4000],
                    "section": (section or None),
                    "category": category,
                    "source": "table",
                    "confidence": 0.9,
                }
            )

    # 去重：同名同分保留首条
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, float | None]] = set()
    for row in rows:
        key = (row["name"], float(row["points"]) if row["points"] is not None else None)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)

    sums = {"quote": 0.0, "business": 0.0, "tech": 0.0, "other": 0.0}
    for row in deduped:
        cat = row.get("category") or "other"
        if cat not in sums:
            cat = "other"
        try:
            sums[cat] += float(row["points"] or 0)
        except (TypeError, ValueError):
            pass
    total = sum(sums.values())
    # 常见综合评分满分 100；亦接受 50–120 的合理总分（避免工程量表 600 误入）
    ok = abs(total - 100.0) < 0.51 if deduped else False
    plausible = bool(deduped) and 50.0 <= total <= 120.0
    has_score_cats = sums["tech"] > 0 or sums["quote"] > 0 or sums["business"] > 0
    accepted = len(deduped) >= 3 and plausible and has_score_cats and (ok or plausible)
    return {
        "rows": deduped,
        "table_count": len(tables),
        "row_count": len(deduped),
        "accepted": accepted,
        "sum_check": {
            "quote": sums["quote"],
            "business": sums["business"],
            "tech": sums["tech"],
            "other": sums["other"],
            "total": total,
            "ok": ok,
            "expected_total": 100,
        },
    }


def tech_titles_from_rows(rows: list[dict[str, Any]]) -> list[str]:
    """技术分类评分项名称 → 技术标目录依据。"""
    out: list[str] = []
    for row in rows:
        if row.get("category") != "tech":
            continue
        name = str(row.get("name") or "").strip()
        if name and name not in out:
            out.append(name)
    return out
