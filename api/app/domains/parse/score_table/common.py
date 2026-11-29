"""评分表：常量、分类与表头/分值共用小工具。"""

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
