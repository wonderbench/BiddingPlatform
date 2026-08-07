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

# 清单标题（附件 / 清单及单价）
_BOQ_TITLE_RE = re.compile(
    r"(?:附件\s*\d+[：:．.]?\s*)?[^\n]{0,40}清单[^\n]{0,40}",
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
    if len(rows) < 2:
        return False
    # 前三行拼接头，判断是否像清单表
    head = " ".join(" ".join(_cell_text(c) for c in r) for r in rows[:3])
    if "项目名称" not in head:
        return False
    return any(h in head for h in ("工程量", "最高限价", "限价", "计量单位", "项目特征"))


def _format_table(title: str, rows: list[list[tuple[str, int]]], max_rows: int = 80) -> str:
    lines: list[str] = []
    if title:
        lines.append(title)
    # 找表头行（含「项目名称」）
    header_idx = 0
    for i, row in enumerate(rows[:5]):
        if any("项目名称" in _cell_text(c) for c in row):
            header_idx = i
            break
    header = rows[header_idx]
    body = rows[header_idx + 1 : header_idx + 1 + max_rows]
    lines.append(" | ".join(_cell_text(c) for c in header))
    lines.append("-" * min(80, max(12, len(lines[-1]))))
    for row in body:
        texts = [_cell_text(c) for c in row]
        # 对齐列数
        padded = texts + [""] * max(0, len(header) - len(texts))
        lines.append(" | ".join(padded[: len(header)]))
    omitted = len(rows) - (header_idx + 1 + len(body))
    if omitted > 0:
        lines.append(f"… 另有 {omitted} 行未展开")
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


def _iter_boq_tables(text: str, *, max_tables: int = 6):
    """与 extract_boq_from_markdown 相同的表发现逻辑。"""
    seen_titles: set[str] = set()
    count = 0
    for m in _TABLE_RE.finditer(text):
        rows = _parse_table(m.group(0))
        if not _is_boq_table(rows):
            continue
        title = _nearby_title(text, m.start())
        key = title or f"table@{m.start()}"
        if key in seen_titles:
            continue
        seen_titles.add(key)
        yield title, rows
        count += 1
        if count >= max_tables:
            break


def extract_boq_items(markdown_text: str, *, max_tables: int = 6) -> list[dict]:
    """从清单 HTML 表抽取结构化行：group/seq/name/feature/unit/qty/price。"""
    if not markdown_text or "<table" not in markdown_text.lower():
        return []

    items: list[dict] = []
    for _title, rows in _iter_boq_tables(markdown_text, max_tables=max_tables):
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
            # 无项目名称则跳过噪声行
            if not name:
                continue
            # 无序号且不像数据行（缺工程量/限价）时当作分组标题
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
                }
            )
    return items


def extract_boq_from_markdown(text: str, *, max_tables: int = 6) -> str:
    """返回可读清单文本；抽不到则空串。"""
    if not text or "<table" not in text.lower():
        return ""

    blocks: list[str] = []
    for title, rows in _iter_boq_tables(text, max_tables=max_tables):
        blocks.append(_format_table(title or "工程量清单", rows))

    return "\n\n".join(blocks).strip()
