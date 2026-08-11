"""从 MinerU Markdown 抽取工程量清单 HTML 表为可读文本与结构化行。

定位含「清单」标题附近、或表头含「项目名称+工程量/限价」的 <table>，
解析单元格后输出便于写标页展示的纯文本，以及可下游使用的清单行字典。
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_SEQ_RE = re.compile(r"^\d+(?:\.\d+)*$")

# 清单附近标题（展示用）
_BOQ_TITLE_RE = re.compile(
    r"(?:附件\s*\d+[：:．.]?\s*)?[^\n]{0,40}清单[^\n]{0,40}",
)
# 附件锚点：只认「附件N：」标题，避免表内「清单」误命中
_ATTACHMENT_HEAD_RE = re.compile(
    r"附件\s*(?P<num>\d+)\s*[：:]",
)
_HEADER_HINTS = ("项目名称", "工程量", "最高限价", "限价单价", "计量单位", "项目特征")

# 表头模糊映射：先匹配更长/更具体的 price 别名
_COL_ALIASES: list[tuple[str, str]] = [
    ("序号", "seq"),
    ("项目名称", "name"),
    ("项目特征", "feature"),
    ("计量单位", "unit"),
    ("工程量", "qty"),
    ("最高限价单价", "price"),
    ("限价单价", "price"),
]


class _TableParser(HTMLParser):
    """解析 table 为行；每格为 (text, colspan)。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[tuple[str, int]]] = []
        self._row: list[tuple[str, int]] | None = None
        self._cell: list[str] | None = None
        self._colspan: int = 1
        self._in_cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._row = []
        elif t in {"td", "th"} and self._row is not None:
            self._cell = []
            self._in_cell = True
            self._colspan = _parse_colspan(attrs)
        elif t == "br" and self._in_cell and self._cell is not None:
            self._cell.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"td", "th"} and self._row is not None and self._cell is not None:
            text = _normalize_cell("".join(self._cell))
            self._row.append((text, self._colspan))
            self._cell = None
            self._in_cell = False
            self._colspan = 1
        elif t == "tr" and self._row is not None:
            if any(c[0].strip() for c in self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._in_cell and self._cell is not None:
            self._cell.append(data)


def _parse_colspan(attrs: list[tuple[str, str | None]]) -> int:
    raw = None
    for k, v in attrs:
        if k.lower() == "colspan":
            raw = v
            break
    if not raw:
        return 1
    try:
        return max(1, int(raw))
    except ValueError:
        return 1


def _normalize_cell(raw: str) -> str:
    s = _BR_RE.sub("\n", raw)
    s = _TAG_RE.sub("", s)
    s = s.replace("\xa0", " ")
    lines = [_SPACE_RE.sub(" ", ln).strip() for ln in s.splitlines()]
    return " / ".join(ln for ln in lines if ln)


def _cell_text(cell: tuple[str, int]) -> str:
    return cell[0]


def _parse_table(html: str) -> list[list[tuple[str, int]]]:
    parser = _TableParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return []
    return parser.rows


def _is_boq_table(rows: list[list[tuple[str, int]]]) -> bool:
    """清单表判定：关键词 或 结构信号（名称列 + 数量/单位/限价列）。"""
    if len(rows) < 2:
        return False
    # 前三行拼接头，判断是否像清单表
    head = " ".join(" ".join(_cell_text(c) for c in r) for r in rows[:3])
    if "项目名称" in head and any(
        h in head for h in ("工程量", "最高限价", "限价", "计量单位", "项目特征", "数量", "单位")
    ):
        return True
    # 结构兜底：有「项目名称」列，且后续行存在短数字单元格（工程量/限价）
    if "项目名称" not in head and "工程或服务名称" not in head and "服务名称" not in head:
        return False
    numeric_hits = 0
    for row in rows[1:8]:
        for cell in row:
            t = _cell_text(cell).strip()
            if re.fullmatch(r"\d+(?:\.\d+)?", t):
                numeric_hits += 1
                break
    return numeric_hits >= 2


def _md_cell(raw: str) -> str:
    """GFM 单元格：压平换行，转义竖线。"""
    s = _SPACE_RE.sub(" ", (raw or "").replace("\n", " ")).strip()
    return s.replace("|", "\\|")


def _format_table(title: str, rows: list[list[tuple[str, int]]], max_rows: int = 80) -> str:
    """输出标准 GFM Markdown 表（便于侧栏/预览阅读；结构化行另见 extract_boq_items）。"""
    lines: list[str] = []
    if title:
        lines.append(f"### {title}")
        lines.append("")
    # 找表头行（含「项目名称」）
    header_idx = 0
    for i, row in enumerate(rows[:5]):
        if any("项目名称" in _cell_text(c) for c in row):
            header_idx = i
            break
    header = rows[header_idx]
    n = len(header)
    body = rows[header_idx + 1 : header_idx + 1 + max_rows]
    head_cells = [_md_cell(_cell_text(c)) for c in header]
    lines.append("| " + " | ".join(head_cells) + " |")
    lines.append("| " + " | ".join("---" for _ in range(n)) + " |")
    for row in body:
        texts = [_md_cell(_cell_text(c)) for c in row]
        padded = texts + [""] * max(0, n - len(texts))
        lines.append("| " + " | ".join(padded[:n]) + " |")
    omitted = len(rows) - (header_idx + 1 + len(body))
    if omitted > 0:
        lines.append("")
        lines.append(f"_… 另有 {omitted} 行未展开（完整条目见结构化清单）_")
    return "\n".join(lines)


def _nearby_title(text: str, table_start: int, window: int = 600) -> str:
    pre = text[max(0, table_start - window) : table_start]
    matches = list(_BOQ_TITLE_RE.finditer(pre))
    if not matches:
        return ""
    raw = matches[-1].group(0)
    raw = _TAG_RE.sub("", raw)
    raw = raw.replace("**", "").strip()
    return _SPACE_RE.sub(" ", raw)[:120]


def _nearby_attachment(text: str, table_start: int, window: int = 1200) -> str | None:
    """表前最近「附件N：」标题 → '附件N'；找不到返回 None。"""
    pre = text[max(0, table_start - window) : table_start]
    plain = _TAG_RE.sub("", pre).replace("**", "")
    matches = list(_ATTACHMENT_HEAD_RE.finditer(plain))
    if not matches:
        return None
    return f"附件{matches[-1].group('num')}"


def _norm_header_key(text: str) -> str:
    """表头比对：去掉空白与换行拼接符。"""
    return re.sub(r"[\s/]+", "", text)


def _match_col_key(header_text: str) -> str | None:
    norm = _norm_header_key(header_text)
    if not norm:
        return None
    for alias, key in _COL_ALIASES:
        if alias in norm:
            return key
    return None


def _map_header_cols(header: list[tuple[str, int]]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for i, cell in enumerate(header):
        key = _match_col_key(_cell_text(cell))
        if key and key not in mapping:
            mapping[key] = i
    return mapping


def _is_header_row(row: list[tuple[str, int]]) -> bool:
    return any("项目名称" in _cell_text(c) for c in row)


def _is_group_row(row: list[tuple[str, int]]) -> bool:
    """分组行：大 colspan 标题，或唯一有意义单元格且非序号。"""
    non_empty = [(t.strip(), cs) for t, cs in row if t.strip()]
    if not non_empty:
        return False
    # 单格且 colspan≥3（如整行合并「道路沿线安全设施」）
    if len(non_empty) == 1 and non_empty[0][1] >= 3:
        return True
    # 唯一有意义单元格、非序号 → 小节标题
    if len(non_empty) == 1 and not _SEQ_RE.match(non_empty[0][0]):
        # 若该行实际有多列数据位但只填了名称且无序号，视为分组
        if len(row) == 1 or non_empty[0][1] > 1:
            return True
        # 单列文本、周围为空：也当作分组
        if len(row) >= 3 and sum(1 for t, _ in row if t.strip()) == 1:
            return True
    return False


def _group_title(row: list[tuple[str, int]]) -> str:
    for text, _ in row:
        t = text.strip()
        if t:
            return t
    return ""


def _cell_at(row: list[tuple[str, int]], idx: int | None) -> str | None:
    if idx is None or idx < 0 or idx >= len(row):
        return None
    t = _cell_text(row[idx]).strip()
    return t or None


def _iter_boq_tables(text: str, *, max_tables: int = 12):
    """发现清单表；携带 attachment（附件N）并跨无标题续表向前继承。"""
    count = 0
    last_attachment: str | None = None
    for m in _TABLE_RE.finditer(text):
        rows = _parse_table(m.group(0))
        if not _is_boq_table(rows):
            continue
        title = _nearby_title(text, m.start())
        att = _nearby_attachment(text, m.start())
        if att:
            last_attachment = att
        else:
            att = last_attachment
        yield title, att, rows
        count += 1
        if count >= max_tables:
            break


def extract_boq_items(markdown_text: str, *, max_tables: int = 12) -> list[dict]:
    """从清单 HTML 表抽取结构化行：group/seq/name/…/attachment。"""
    if not markdown_text or "<table" not in markdown_text.lower():
        return []

    items: list[dict] = []
    for _title, attachment, rows in _iter_boq_tables(markdown_text, max_tables=max_tables):
        header_idx = next(
            (i for i, row in enumerate(rows[:8]) if _is_header_row(row)),
            None,
        )
        if header_idx is None:
            continue
        col_map = _map_header_cols(rows[header_idx])
        if "name" not in col_map:
            continue

        current_group: str | None = None
        for row in rows[header_idx + 1 :]:
            if _is_header_row(row):
                col_map = _map_header_cols(row)
                continue
            if _is_group_row(row):
                g = _group_title(row)
                if g:
                    current_group = g
                continue

            name = _cell_at(row, col_map.get("name"))
            seq = _cell_at(row, col_map.get("seq"))
            if not name:
                continue
            qty = _cell_at(row, col_map.get("qty"))
            price = _cell_at(row, col_map.get("price"))
            if not seq and not qty and not price:
                current_group = name
                continue

            items.append(
                {
                    "group": current_group,
                    "seq": seq,
                    "name": name,
                    "feature": _cell_at(row, col_map.get("feature")),
                    "unit": _cell_at(row, col_map.get("unit")),
                    "qty": qty,
                    "price": price,
                    # 所属附件标题锚点，供多标段过滤（L2）
                    "attachment": attachment,
                }
            )
    return items


def extract_boq_from_markdown(text: str, *, max_tables: int = 12) -> str:
    """返回可读清单文本；抽不到则空串。"""
    if not text or "<table" not in text.lower():
        return ""

    blocks: list[str] = []
    for title, attachment, rows in _iter_boq_tables(text, max_tables=max_tables):
        label = title or attachment or "工程量清单"
        blocks.append(_format_table(label, rows))

    return "\n\n".join(blocks).strip()
