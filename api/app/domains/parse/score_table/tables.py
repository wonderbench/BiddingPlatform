"""评分表：HTML 表规则拆行与技术分类标题。"""

from __future__ import annotations

import re
from typing import Any

from lxml import html as lxml_html

from app.domains.parse.score_table.common import (
    _BAD_NAME_RE,
    _HEADER_NOISE,
    _QUOTE_RE,
    _cell_text,
    _coerce_factor_points,
    _is_header_row,
    _iter_score_tables,
    _parse_points,
    classify_score_row,
)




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
            joined = " ".join(texts).strip()
            # 表首大类标题（整表名）：检测实施方案 / 主要人员 / 其他因素-业绩
            compact_join = re.sub(r"\s+", "", joined)
            if (
                (
                    len(texts) == 1
                    or (
                        len(joined) <= 48
                        and not _parse_points(joined)
                        and not _is_header_row(texts)
                        and any(
                            k in compact_join
                            for k in (
                                "实施方案",
                                "主要人员",
                                "业绩",
                                "履约信誉",
                                "财务能力",
                                "技术能力",
                                "投标报价",
                                "评标价",
                                "检测设备",
                            )
                        )
                    )
                )
                and "评审标准" not in compact_join
                and "最大值" not in compact_join
            ):
                if len(joined) >= 2:
                    # 「其他因素-履约信誉 最最」→ 取信誉段
                    section = re.split(r"最最|最大值", joined)[0].strip() or joined
                    section = re.sub(r"\s+", "", section)
                    if "最最" in joined or "最大值" in joined:
                        max_min_layout = True
                    continue
            if _is_header_row(texts):
                # 仅表头显式「最大值/最小值」时启用区间列布局
                compact_h = re.sub(r"\s+", "", joined)
                if "最大值" in joined and "最小值" in joined:
                    max_min_layout = True
                # 破损表头「最最 / 小 值值」也按最大值布局
                elif ("最" in compact_h and "值" in compact_h) or (
                    "小值" in compact_h and ("评审" in compact_h or "因素" in compact_h)
                ):
                    max_min_layout = True
                continue
            if section and ("最最" in section or section.endswith("信誉")):
                # 信誉破损表无标准最大值表头时仍按区间列解析
                pass
            if "分值构成" in joined or (
                "商务技术部分" in joined and "报价" in joined and len(texts) <= 3
            ):
                continue

            # 常见：合并单元格 → 左侧大类 | 名称 | 分值 | 细则
            # 最大值布局：序号 | 因素 | 标准 | 最大值 | 最小值
            points: float | None = None
            name = ""
            detail = ""
            pts_raw = ""
            if max_min_layout and len(texts) >= 5:
                name = texts[1]
                detail = texts[2]
                pts_raw = texts[3]
                points = _parse_points(pts_raw)
                # 保留评审标准正文；仅标准为空时用区间占位
                if not detail.strip():
                    pts_min = _parse_points(texts[4])
                    if points is not None and pts_min is not None:
                        detail = f"评分区间 {pts_min}–{points}"
            elif len(texts) >= 4:
                maybe_section, name, pts_cell, detail = (
                    texts[0],
                    texts[1],
                    texts[2],
                    texts[3],
                )
                if maybe_section and len(maybe_section) <= 40 and not max_min_layout:
                    section = maybe_section
                pts_raw = pts_cell
                points = _parse_points(pts_cell)
                # 4 列最大值布局：因素 | 标准 | 最大 | 最小
                if max_min_layout and len(texts) == 4:
                    name, detail, pts_raw = texts[0], texts[1], texts[2]
                    points = _parse_points(pts_raw)
            elif len(texts) == 3:
                # 破损最大值表：空|评审标准长文|10 10
                if (
                    max_min_layout
                    and not texts[0].strip()
                    and len(texts[1].strip()) >= 40
                ):
                    name = section or "评分项"
                    detail = texts[1]
                    pts_raw = texts[2]
                    points = _parse_points(pts_raw)
                else:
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
                        pts_raw = pts_cell
                        detail = f"评分区间 {pts_b}–{pts_a}"
                    elif pts_a is not None:
                        points = pts_a
                        pts_raw = pts_cell
                    elif _parse_points(name) is None:
                        # 名称 | 细则（无独立分值列）
                        detail = f"{pts_cell} {detail}".strip()
                        points = None
                    else:
                        points = _parse_points(name) or pts_b
            elif len(texts) == 2:
                name, detail = texts[0], texts[1]
                # 长细则里常夹「90」「8分」等，勿当因素满分
                points = _parse_points(name)
                if points is None and len(detail.strip()) <= 12:
                    points = _parse_points(detail)
                    pts_raw = detail
                else:
                    pts_raw = name if points is not None else ""
            else:
                continue

            name = (name or "").strip()
            detail = (detail or "").strip()
            # MinerU 跨页拆表：前列全空、仅细则续写 → 并入上一条
            if rows and not name and points is None and detail:
                prev = rows[-1]
                prev["detail"] = f"{prev.get('detail') or ''}{detail}"[:4000]
                continue
            # 空名但有长评审标准：挂到当前大类（履约信誉破损表）
            if not name and detail and len(detail) >= 40 and section:
                name = section
            # 「项目」+「人」拆行 → 项目负责人
            if rows and name in ("人",) and str(rows[-1].get("name") or "") in (
                "项目",
                "项目负",
            ):
                prev = rows[-1]
                prev["name"] = "项目负责人"
                if detail and not str(detail).startswith("评分区间"):
                    prev["detail"] = f"{prev.get('detail') or ''}{detail}"[:4000]
                # 续行分值常为 OCR 残片 00，不得覆盖已解析的满分
                if points is not None and points > 0:
                    if prev.get("points") is None or float(prev.get("points") or 0) <= 0:
                        prev["points"] = _coerce_factor_points(
                            pts_raw, points, max_min_layout=max_min_layout
                        )
                continue
            name = re.sub(r"\s+", "", name)  # 「检 测设备」→「检测设备」
            if not name or name in _HEADER_NOISE or _BAD_NAME_RE.match(name):
                continue
            if name == "项目" and len(detail) < 20:
                continue
            if "分值构成" in name:
                continue
            if re.search(r"办法|条款号|不足\s*3\s*家|款号名称", name):
                continue
            # 大类行：仅「报价部分（10分）」等
            if _QUOTE_RE.search(name) and points is None:
                points = _parse_points(name)
                if points is not None and not detail:
                    detail = name
            if points is None:
                points = _parse_points(detail[:40])
            points = _coerce_factor_points(pts_raw, points, max_min_layout=max_min_layout)
            # 有名无分：仍保留为 partial 行（后续 prose/LLM 可补分）
            if points is None:
                if len(name) < 2 or len(name) > 80:
                    continue
                # 无分但细则够长：仍保留（用大类 prose 分回填）
                if len(detail) < 40 and name == section:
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
