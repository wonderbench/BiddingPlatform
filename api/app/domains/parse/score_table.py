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
    "评序审因素",  # MinerU 粘连「评审因素」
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
    r"业绩|总监|项目经理|人员配置|人员配备|主要人员|项目负责人|职称|注册|资格|类似项目|从业"
)
# 技术方案主观项
_TECH_RE = re.compile(
    r"方案|进度|成本|质量|安全|组织协调|风险|关键点|措施|技术标|服务方案|"
    r"监理服务|控制策略|检测方法|实施方案|工作大纲"
)
_QUOTE_RE = re.compile(r"报价|投标报价|价格分|价格得分|评标价")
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


def _coerce_factor_points(
    raw_cell: str, pts: float | None, *, max_min_layout: bool
) -> float | None:
    """单因素分值纠偏：MinerU 常把 24.00 粘成 2400，把 10.00 粘成 100。

    仅在最大值/最小值布局启用；>100 仍无法纠偏则丢弃。
    """
    if pts is None:
        return None
    raw = (raw_cell or "").strip()
    if max_min_layout and pts == 100 and re.fullmatch(r"100(?:\.0+)?", raw):
        # 「10.00」失小数点 → 100
        return 10.0
    if 0 < pts <= 100:
        return pts
    if max_min_layout and pts > 100 and pts <= 10000:
        # 2400 / 2000 / 2700 → 24 / 20 / 27
        if re.fullmatch(r"\d+", raw) or re.fullmatch(r"\d+\.", raw):
            scaled = pts / 100.0
            if 0.5 <= scaled <= 100:
                return scaled
    if pts > 100:
        return None
    if pts <= 0:
        # 「000」「00」为 OCR 丢分，不当真实 0（留给大类余量回补）
        if max_min_layout and re.fullmatch(r"0{2,3}(?:\.0+)?", raw):
            return None
        return 0.0 if max_min_layout else None
    return pts


def _backfill_section_child_points(
    children: list[dict[str, Any]], sec_pts: float | None
) -> None:
    """大类满分已知时，对唯一丢分（None/0）子项回补余量。

    例：实施方案 24 = 程序方法 10 + 保证措施 9 + 重点难点(OCR 000) → 回补 5。
    """
    if sec_pts is None or sec_pts <= 0 or len(children) < 2:
        return
    missing: list[dict[str, Any]] = []
    known_sum = 0.0
    for child in children:
        try:
            pts = float(child["points"]) if child.get("points") is not None else None
        except (TypeError, ValueError):
            pts = None
        if pts is None or pts == 0:
            missing.append(child)
        else:
            known_sum += pts
    if len(missing) != 1:
        return
    rem = round(float(sec_pts) - known_sum, 2)
    if 0.5 <= rem <= 100 and rem <= float(sec_pts) + 1e-6:
        missing[0]["points"] = rem
        missing[0]["confidence"] = min(float(missing[0].get("confidence") or 0.7), 0.72)


_BAD_NAME_RE = re.compile(
    r"^(?:评\s*审\s*因素|评分因素|评审标准|评审项目|序号|最大值|最小值|满分|"
    r"分值|人|最最|小\s*值值|因素|值值)$"
)

def _header_flags(head: str) -> dict[str, bool]:
    """表头语义标志，便于单测与别名扩展。"""
    # 去空白后再匹配，兼容「评 审 因素」「最 大 值」
    compact = re.sub(r"\s+", "", head or "")
    return {
        "factor": any(h in head or h in compact for h in _FACTOR_HINTS),
        "points": any(h in head or h in compact for h in _POINTS_HINTS),
        "detail": any(h in head or h in compact for h in _DETAIL_HINTS),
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
    # 破损短表：检测设备 / 信用等级（避免把评标办法前附表长文误收）
    if len(block) <= 900:
        body = _strip_md_noise(block[:1200])
        if any(k in body for k in ("检测设备", "信用等级", "信用分")) and "分" in body:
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


def extract_prose_score_items(markdown_text: str, *, limit: int = 40) -> list[dict[str, Any]]:
    """从评分证据区补抽「名称：N分」，不依赖整洁换行。

    MinerU 常把分值构成挤在同一单元格：`检测实施方案:24.00分 主要人员：27.00分`。
    """
    raw = markdown_text or ""
    if not raw.strip():
        return []
    # 去标签后压空白，便于跨单元格匹配
    text = _TAG_RE.sub(" ", raw)
    text = re.sub(r"\s+", " ", text)
    patterns = (
        re.compile(
            r"(?P<name>[\u4e00-\u9fffA-Za-z0-9（）()\-、/]{2,40}?)"
            r"\s*[：:]\s*(?P<pts>\d+(?:\.\d+)?)\s*分"
        ),
        re.compile(
            r"(?P<name>[\u4e00-\u9fffA-Za-z0-9（）()\-、/]{2,40}?)"
            r"\s*[（(]\s*(?P<pts>\d+(?:\.\d+)?)\s*分\s*[）)]"
        ),
    )
    noise = re.compile(
        r"总分|满分合计|商务技术部分|报价部分|分值构成|共计|合计|条款|办法|"
        r"不得|应当|否则|评分分值构成"
    )
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pat in patterns:
        for m in pat.finditer(text):
            name = (m.group("name") or "").strip(" ，,;；、")
            # 截掉前缀噪声（如「……构成 其他因素-业绩」/「分100其他因素-财务能力」）
            name = re.split(r"\s+", name)[-1] if name else ""
            name = re.sub(r"^分\d+(?:\.\d+)?", "", name).strip("-—_ ")
            if not name or len(name) < 2 or noise.search(name) or _BAD_NAME_RE.match(name):
                continue
            if name in seen:
                continue
            # 名称须以汉字/字母起笔，避免「分100其他因素」残留
            if not re.match(r"^[\u4e00-\u9fffA-Za-z]", name):
                continue
            pts = _parse_points(m.group("pts"))
            if pts is None or pts < 0 or pts > 100:
                continue
            # 0 分项保留（如财务能力:0分），但跳过纯噪声
            seen.add(name)
            category = classify_score_row(name)
            rows.append(
                {
                    "name": name[:200],
                    "points": pts,
                    "detail": f"{name}：{pts}分",
                    "section": None,
                    "category": category,
                    "source": "prose",
                    "confidence": 0.7,
                }
            )
            if len(rows) >= limit:
                return rows
    return rows


def prose_items_look_complete(rows: list[dict[str, Any]]) -> bool:
    """分值构成正文项是否可当作强结果（免 LLM）。"""
    scored = [r for r in rows if r.get("points") is not None]
    if len(scored) < 3:
        return False
    total = 0.0
    for r in scored:
        try:
            total += float(r["points"])
        except (TypeError, ValueError):
            return False
    return 50.0 <= total <= 120.0


def _row_detail_quality(row: dict[str, Any]) -> int:
    d = str(row.get("detail") or "").strip()
    if len(d) < 20:
        return 0
    # 排除仅「名称：N分」或「评分区间」占位
    if re.fullmatch(r".{1,40}：\d+(?:\.\d+)?分", d):
        return 0
    if d.startswith("评分区间"):
        return 1
    return len(d)


def _section_match(section_name: str, row: dict[str, Any]) -> bool:
    """判断表行是否属于某分值构成大类。"""
    sec = str(section_name or "").strip()
    if not sec:
        return False
    row_sec = str(row.get("section") or "").strip()
    name = str(row.get("name") or "").strip()
    if row_sec and (sec in row_sec or row_sec in sec):
        return True
    if name and (sec in name or name in sec):
        return True
    # 子因素关键词
    aliases: list[tuple[str, tuple[str, ...]]] = [
        ("检测实施方案", ("检测工作", "程序与方法", "重点和难点", "保证措施")),
        ("主要人员", ("项目负责人", "项目经理", "主要人员")),
        ("业绩", ("企业业绩", "业绩")),
        ("履约信誉", ("信誉", "信用等级", "履约")),
        ("技术能力", ("检测设备", "技术能力")),
        ("财务能力", ("财务",)),
        ("评标价", ("评标价", "投标报价")),
    ]
    for key, words in aliases:
        if key in sec:
            return any(w in name or w in row_sec for w in words)
    return False


def _markdown_plain_for_score(markdown: str) -> str:
    text = _TAG_RE.sub(" ", markdown or "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _find_quote_formula_fragment(plain: str) -> str | None:
    """从前附表邻区抓取评标价（1）（2）计分条文（不臆造缺失的（3））。"""
    m = re.search(
        r"[（(]\s*1\s*[）)][^（(]{8,220}?"
        r"[（(]\s*2\s*[）)][^（(]{8,380}?(?:80\s*%|评标价平均值|投标人的评标价)",
        plain,
        re.S,
    )
    if m:
        return re.sub(r"\s+", " ", m.group(0)).strip()[:1500]
    m = re.search(
        r"投标人的评标价低于评标价平均值[^。]{0,100}。(?:[^。]{0,140}。){0,3}",
        plain,
    )
    if m:
        return re.sub(r"\s+", " ", m.group(0)).strip()[:1500]
    return None


def _extend_truncated_detail(plain: str, detail: str) -> str:
    """细则末尾像半截时，仅在证据区能定位到续写时拼接（不补造 OCR 缺失字）。"""
    d = (detail or "").strip()
    # 半截细则通常已有一定长度；过短则不猜续写
    if len(d) < 16 or re.search(r"[。；;！!]$", d):
        return d
    if not re.search(r"(?:专业高|加\s*\d|基本分\s*\d+|得\s*\d+\s*分)$", d):
        return d
    tail = d[-min(16, len(d)) :]
    idx = plain.find(tail)
    if idx < 0:
        tail = d[-8:]
        idx = plain.find(tail)
    if idx < 0:
        return d
    rest = plain[idx + len(tail) : idx + len(tail) + 180]
    m = re.match(r"\s*([^。\n]{1,120}(?:。|分[；;。]|最多加\s*\d+\s*分))", rest)
    if not m:
        return d
    add = m.group(1).strip()
    if not add or add in d:
        return d
    return (d + add)[:4000]


def polish_score_rows_from_markdown(
    markdown: str, rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """证据区补挂：评标价公式、截断细则续写、履约信誉续表。"""
    if not rows:
        return list(rows or [])
    plain = _markdown_plain_for_score(markdown)
    quote_frag = _find_quote_formula_fragment(plain)
    out: list[dict[str, Any]] = []
    for row in rows:
        neu = dict(row)
        name = str(neu.get("name") or "")
        detail = str(neu.get("detail") or "").strip()

        if "评标价" in name and quote_frag:
            if not re.search(r"评标价平均值|低于评标价|评标价得分", detail):
                if _row_detail_quality(neu) >= 40:
                    neu["detail"] = f"{detail}\n{quote_frag}"[:4000]
                else:
                    neu["detail"] = quote_frag[:4000]
                src = str(neu.get("source") or "table")
                if "quote_formula" not in src:
                    neu["source"] = f"{src}+quote_formula"

        extended = _extend_truncated_detail(plain, str(neu.get("detail") or ""))
        if extended != str(neu.get("detail") or ""):
            neu["detail"] = extended

        if ("履约" in name or "信誉" in name) and "苏交规" not in str(
            neu.get("detail") or ""
        ):
            m = re.search(r"依据苏交规[^。]{8,220}。?", plain)
            if m:
                base = str(neu.get("detail") or "").strip()
                neu["detail"] = (f"{base}\n{m.group(0)}" if base else m.group(0))[:4000]

        neu["category"] = classify_score_row(
            str(neu.get("name") or ""),
            str(neu.get("detail") or ""),
            str(neu.get("section") or ""),
        )
        out.append(neu)
    return out


def merge_prose_with_table_details(
    prose_rows: list[dict[str, Any]],
    table_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """正文定大类分值，表内评审标准补细则；有细则的子因素优先展开。

    - 某大类下表行细则够长 → 输出子因素（带评审标准），分值尽量沿用表内纠偏值
    - 子项 OCR 丢分时用大类满分回补余量
    - 否则保留大类 prose 项，若表有同名/同大类长细则则替换 detail
    """
    if not prose_rows:
        return list(table_rows or [])
    if not table_rows:
        return list(prose_rows)

    used: set[int] = set()
    out: list[dict[str, Any]] = []

    for prose in prose_rows:
        sec_name = str(prose.get("name") or "").strip()
        try:
            sec_pts = float(prose["points"]) if prose.get("points") is not None else None
        except (TypeError, ValueError):
            sec_pts = None

        matched: list[tuple[int, dict[str, Any]]] = []
        for i, row in enumerate(table_rows):
            if i in used:
                continue
            if _section_match(sec_name, row) and _row_detail_quality(row) >= 20:
                matched.append((i, row))

        # 多子因素：展开；单行且名称≈大类：合成一条
        rich = [m for m in matched if _row_detail_quality(m[1]) >= 20]
        if len(rich) >= 2 or (
            len(rich) == 1
            and str(rich[0][1].get("name") or "") not in ("", sec_name)
            and sec_name not in str(rich[0][1].get("name") or "")
        ):
            children: list[dict[str, Any]] = []
            for i, row in rich:
                used.add(i)
                neu = dict(row)
                neu["section"] = sec_name
                try:
                    child_pts = float(neu["points"]) if neu.get("points") is not None else None
                except (TypeError, ValueError):
                    child_pts = None
                # 子项分远超大类满分 → OCR 噪声（如技术能力 9 下的 90）
                if (
                    sec_pts is not None
                    and child_pts is not None
                    and child_pts > sec_pts
                    and child_pts >= 50
                ):
                    neu["points"] = None
                    child_pts = None
                if child_pts is None and sec_pts is not None and len(rich) == 1:
                    neu["points"] = sec_pts
                neu["source"] = "table+prose"
                neu["confidence"] = max(float(neu.get("confidence") or 0), 0.75)
                # 展开后按子因素名重分类（如 项目负责人 → business）
                neu["category"] = classify_score_row(
                    str(neu.get("name") or ""),
                    str(neu.get("detail") or ""),
                    sec_name,
                )
                children.append(neu)
            _backfill_section_child_points(children, sec_pts)
            out.extend(children)
            continue

        if len(rich) == 1:
            i, row = rich[0]
            used.add(i)
            neu = dict(prose)
            neu["detail"] = str(row.get("detail") or neu.get("detail") or "")[:4000]
            if row.get("name") and _row_detail_quality(row) >= 40:
                # 大类仅一条细则时，名称可用更具体的因素名
                factor_name = str(row.get("name") or "").strip()
                if factor_name and factor_name != sec_name and len(factor_name) >= 2:
                    neu["name"] = factor_name
            neu["section"] = sec_name
            neu["source"] = "prose+table"
            neu["confidence"] = 0.8
            neu["category"] = classify_score_row(
                str(neu.get("name") or ""),
                str(neu.get("detail") or ""),
                sec_name,
            )
            out.append(neu)
            continue

        # 无表细则：尝试把同名表行的短 detail 换掉
        neu = dict(prose)
        for i, row in enumerate(table_rows):
            if i in used:
                continue
            if _section_match(sec_name, row) and _row_detail_quality(row) > _row_detail_quality(neu):
                neu["detail"] = str(row.get("detail") or "")[:4000]
                used.add(i)
                neu["source"] = "prose+table"
                break
        out.append(neu)

    # 尚未归入大类、但细则很长的表行：追加，避免丢细则
    for i, row in enumerate(table_rows):
        if i in used:
            continue
        if _row_detail_quality(row) < 80:
            continue
        name = str(row.get("name") or "").strip()
        if not name or _BAD_NAME_RE.match(name):
            continue
        if re.search(r"办法|条款号|不足\s*3\s*家|款号|评审因素与评审标准", name):
            continue
        if any(str(x.get("name") or "") == name for x in out):
            continue
        # 检测设备归入技术能力若尚未有细则
        if "检测设备" in name:
            for j, item in enumerate(out):
                if "技术能力" in str(item.get("name") or "") and _row_detail_quality(item) < 40:
                    neu = dict(item)
                    neu["detail"] = str(row.get("detail") or "")[:4000]
                    # 技术能力满分用 prose，不采用 OCR 误读的 90
                    neu["source"] = "prose+table"
                    out[j] = neu
                    used.add(i)
                    break
            if i in used:
                continue
        out.append(dict(row))
    return out
