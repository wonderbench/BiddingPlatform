"""评分表：正文散列评分项抽取、润色与合并。"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.score_table.common import (
    _BAD_NAME_RE,
    _TAG_RE,
    _backfill_section_child_points,
    _parse_points,
    classify_score_row,
)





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
