"""评分 HTML 表：规则拆行 + 四分类 + 分值合计验真。

优先消费 MinerU 保留的 <table>，避免 LLM 整表重抄。
分类：quote / business / tech / other（目录只取 tech）。

认表策略（通用性）：
1. 关键词别名：因素列 + 分值列（含最大值/满分/权重等）
2. 结构信号：多行末列含数字、首列短标题样因素名
3. accepted / accepted_partial：满分验真失败时仍保留可用行
"""

from __future__ import annotations

import re
from typing import Any

from lxml import html as lxml_html

_TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)
_POINTS_RE = re.compile(r"(\d+(?:\.\d+)?)")
_TAG_RE = re.compile(r"<[^>]+>")
_NUM_CELL_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(?:分)?\s*$")

# 商务列 / 分值列 / 细则列别名（覆盖「最大值」「评审项目」等排版）
_FACTOR_HINTS = (
    "评分因素",
    "评审因素",
    "评标因素",
    "评审项目",
    "评分项目",
    "评审内容",
)
_POINTS_HINTS = (
    "分值",
    "得分",
    "满分",
    "标准分",
    "权重",
    "最大值",
    "最高分",
)
_DETAIL_HINTS = (
    "评分细则",
    "评审标准",
    "详细评审",
    "评分标准",
    "评审细则",
    "最小值",  # 与最大值配对时常出现
)

# 商务客观常见项（业绩/人员/证书类）
_BUSINESS_RE = re.compile(
    r"业绩|总监|项目经理|人员配置|人员配备|职称|注册|资格|类似项目|从业"
)
# 技术方案主观项
_TECH_RE = re.compile(
    r"方案|进度|成本|质量|安全|组织协调|风险|关键点|措施|技术标|服务方案|"
    r"监理服务|控制策略|检测方法|实施方案|工作大纲"
)
_QUOTE_RE = re.compile(r"报价|投标报价|价格分|价格得分")
_HEADER_NOISE = ("评分因素", "分值", "评分细则", "评审因素", "最大值", "最小值", "满分")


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


def _header_flags(head: str) -> dict[str, bool]:
    """表头语义标志，便于单测与别名扩展。"""
    return {
        "factor": any(h in head for h in _FACTOR_HINTS),
        "points": any(h in head for h in _POINTS_HINTS),
        "detail": any(h in head for h in _DETAIL_HINTS),
    }


def _structural_score_signal(block: str) -> bool:
    """无标准表头时：看结构是否像评分表（多行短标题 + 数字分值列）。"""
    try:
        root = lxml_html.fragment_fromstring(block, create_parent="div")
    except Exception:  # noqa: BLE001
        return False
    trs = root.xpath(".//tr")
    if len(trs) < 4:
        return False
    numeric_rows = 0
    short_name_rows = 0
    for tr in trs[1:12]:
        cells = [_cell_text(c) for c in tr.xpath("./td|./th")]
        if len(cells) < 2:
            continue
        # 末列或倒数第二列像分值
        tail = cells[-1] if len(cells) == 2 else cells[2] if len(cells) >= 3 else cells[-1]
        if _NUM_CELL_RE.match(tail) or (
            _parse_points(tail) is not None and len(tail) <= 12
        ):
            numeric_rows += 1
        name = cells[0] if len(cells) <= 3 else cells[1]
        if 2 <= len(name) <= 40 and not _NUM_CELL_RE.match(name):
            short_name_rows += 1
    return numeric_rows >= 3 and short_name_rows >= 3


def _is_score_table_block(block: str) -> bool:
    head = _strip_md_noise(block[:500])
    flags = _header_flags(head)
    if (flags["factor"] and flags["points"]) or (flags["detail"] and flags["points"]):
        return True
    # 结构兜底：避免仅因「最大值/最小值」排版漏表
    if flags["points"] and _structural_score_signal(block):
        return True
    if flags["factor"] and _structural_score_signal(block):
        return True
    return False


def _iter_score_tables(markdown_text: str) -> list[str]:
    """仅返回带评分表头语义或结构信号的 table，避免普通数量表误入。"""
    text = markdown_text or ""
    preferred: list[str] = []
    for m in _TABLE_RE.finditer(text):
        block = m.group(0)
        if _is_score_table_block(block):
            preferred.append(block)
    return preferred


def _is_header_row(texts: list[str]) -> bool:
    joined = " ".join(texts)
    flags = _header_flags(joined)
    if flags["factor"] and flags["points"]:
        return True
    if flags["detail"] and flags["points"]:
        return True
    # 「最大值 / 最小值」配对表头
    if "最大值" in joined and ("最小值" in joined or "评分" in joined or "评审" in joined):
        return True
    return False


def parse_score_tables(markdown_text: str) -> dict[str, Any]:
    """从 Markdown 内 HTML 表解析评分行。

    返回：
      rows, sum_check, table_count, row_count, accepted, accepted_partial
    - accepted：行数≥3、总分合理、含 quote/business/tech
    - accepted_partial：有可用行但未达 accepted（供 enrich 保留并可选 LLM 补全）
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
        max_min_layout = False
        for tr in root.xpath(".//tr"):
            cells = tr.xpath("./td|./th")
            if not cells:
                continue
            texts = [_cell_text(c) for c in cells]
            joined = " ".join(texts)
            if _is_header_row(texts):
                # 仅表头显式「最大值/最小值」时启用区间列布局
                if "最大值" in joined and "最小值" in joined:
                    max_min_layout = True
                continue
            if "分值构成" in joined or (
                "商务技术部分" in joined and "报价" in joined and len(texts) <= 3
            ):
                continue

            # 常见：合并单元格 → 左侧大类 | 名称 | 分值 | 细则
            points: float | None = None
            name = ""
            detail = ""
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
                pts_a = _parse_points(pts_cell)
                pts_b = _parse_points(detail)
                # 名称 | 最大值 | 最小值 → 取最大值作满分（须表头确认）
                if (
                    max_min_layout
                    and pts_a is not None
                    and pts_b is not None
                    and len(pts_cell.strip()) <= 12
                    and len(detail.strip()) <= 12
                ):
                    points = pts_a
                    detail = f"评分区间 {pts_b}–{pts_a}"
                elif pts_a is not None:
                    points = pts_a
                elif _parse_points(name) is None:
                    # 名称 | 细则（无独立分值列）
                    detail = f"{pts_cell} {detail}".strip()
                    points = None
                else:
                    points = _parse_points(name) or pts_b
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
            if not name or name in _HEADER_NOISE:
                continue
            if "分值构成" in name:
                continue
            # 大类行：仅「报价部分（10分）」等
            if _QUOTE_RE.search(name) and points is None:
                points = _parse_points(name)
                if points is not None and not detail:
                    detail = name
            if points is None:
                points = _parse_points(detail[:40])

            # 有名无分：仍保留为 partial 行（后续 prose/LLM 可补分）
            if points is None:
                if len(name) < 2 or len(name) > 80:
                    continue
                category = classify_score_row(name, detail, section)
                rows.append(
                    {
                        "name": name[:200],
                        "points": None,
                        "detail": (detail or name)[:4000],
                        "section": (section or None),
                        "category": category,
                        "source": "table",
                        "confidence": 0.55,
                    }
                )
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

    # 去重：同名同分保留首条；同名无分与有分合并时保留有分
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, float | None]] = set()
    by_name: dict[str, int] = {}
    for row in rows:
        key = (row["name"], float(row["points"]) if row["points"] is not None else None)
        if key in seen:
            continue
        name = row["name"]
        if name in by_name and row["points"] is not None:
            prev_i = by_name[name]
            if deduped[prev_i].get("points") is None:
                deduped[prev_i] = row
                seen.add(key)
                continue
        if name in by_name and row["points"] is None:
            continue
        seen.add(key)
        by_name[name] = len(deduped)
        deduped.append(row)

    sums = {"quote": 0.0, "business": 0.0, "tech": 0.0, "other": 0.0}
    scored_count = 0
    for row in deduped:
        cat = row.get("category") or "other"
        if cat not in sums:
            cat = "other"
        try:
            pts = float(row["points"]) if row["points"] is not None else None
        except (TypeError, ValueError):
            pts = None
        if pts is None:
            continue
        scored_count += 1
        sums[cat] += pts
    total = sum(sums.values())
    # 常见综合评分满分 100；亦接受 50–120 的合理总分（避免工程量表 600 误入）
    ok = abs(total - 100.0) < 0.51 if scored_count else False
    plausible = scored_count >= 3 and 50.0 <= total <= 120.0
    has_score_cats = sums["tech"] > 0 or sums["quote"] > 0 or sums["business"] > 0
    accepted = scored_count >= 3 and plausible and has_score_cats and (ok or plausible)
    # partial：有行但未达 accepted（含仅有名无分、总分偏离）
    accepted_partial = (not accepted) and len(deduped) >= 2 and (
        scored_count >= 2 or has_score_cats or any(r.get("points") is None for r in deduped)
    )
    return {
        "rows": deduped,
        "table_count": len(tables),
        "row_count": len(deduped),
        "accepted": accepted,
        "accepted_partial": accepted_partial,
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


def extract_prose_score_items(markdown_text: str, *, limit: int = 40) -> list[dict[str, Any]]:
    """从评分章正文补抽「名称：N分 / 名称（N分）」行，不依赖 HTML 表。

    仅作表规则不足时的补充；调用方应限定在评分证据区内。
    """
    text = markdown_text or ""
    if not text.strip():
        return []
    # 名称：24.00分 / 名称（24分）/ 名称 24分
    patterns = (
        re.compile(
            r"(?m)^\s*(?:\d+[\.、．]\s*)?(?P<name>[\u4e00-\u9fffA-Za-z0-9（）()、/]{2,40})"
            r"[：:\s]+(?P<pts>\d+(?:\.\d+)?)\s*分"
        ),
        re.compile(
            r"(?m)^\s*(?:\d+[\.、．]\s*)?(?P<name>[\u4e00-\u9fffA-Za-z0-9（）()、/]{2,40})"
            r"[（(]\s*(?P<pts>\d+(?:\.\d+)?)\s*分\s*[）)]"
        ),
    )
    noise = re.compile(
        r"总分|满分合计|商务技术部分|报价部分|分值构成|共计|合计"
    )
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pat in patterns:
        for m in pat.finditer(text):
            name = (m.group("name") or "").strip()
            if not name or noise.search(name) or name in seen:
                continue
            pts = _parse_points(m.group("pts"))
            if pts is None or pts <= 0 or pts > 100:
                continue
            seen.add(name)
            category = classify_score_row(name)
            rows.append(
                {
                    "name": name[:200],
                    "points": pts,
                    "detail": name,
                    "section": None,
                    "category": category,
                    "source": "prose",
                    "confidence": 0.65,
                }
            )
            if len(rows) >= limit:
                return rows
    return rows
