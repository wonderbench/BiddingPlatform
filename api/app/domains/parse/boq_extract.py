"""从 MinerU Markdown 抽取工程量清单 HTML 表为可读文本。

定位含「清单」标题附近、或表头含「项目名称+工程量/限价」的 <table>，
解析单元格后输出便于写标页展示的纯文本（无需 LLM）。
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")

# 清单标题（附件 / 清单及单价）
_BOQ_TITLE_RE = re.compile(
    r"(?:附件\s*\d+[：:．.]?\s*)?[^\n]{0,40}清单[^\n]{0,40}",
)
_HEADER_HINTS = ("项目名称", "工程量", "最高限价", "限价单价", "计量单位", "项目特征")


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._in_cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._row = []
        elif t in {"td", "th"} and self._row is not None:
            self._cell = []
            self._in_cell = True
        elif t == "br" and self._in_cell and self._cell is not None:
            self._cell.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"td", "th"} and self._row is not None and self._cell is not None:
            text = _normalize_cell("".join(self._cell))
            self._row.append(text)
            self._cell = None
            self._in_cell = False
        elif t == "tr" and self._row is not None:
            if any(c.strip() for c in self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._in_cell and self._cell is not None:
            self._cell.append(data)


def _normalize_cell(raw: str) -> str:
    s = _BR_RE.sub("\n", raw)
    s = _TAG_RE.sub("", s)
    s = s.replace("\xa0", " ")
    lines = [_SPACE_RE.sub(" ", ln).strip() for ln in s.splitlines()]
    return " / ".join(ln for ln in lines if ln)


def _parse_table(html: str) -> list[list[str]]:
    parser = _TableParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return []
    return parser.rows


def _is_boq_table(rows: list[list[str]]) -> bool:
    if len(rows) < 2:
        return False
    # 前三行拼接头，判断是否像清单表
    head = " ".join(" ".join(r) for r in rows[:3])
    if "项目名称" not in head:
        return False
    return any(h in head for h in ("工程量", "最高限价", "限价", "计量单位", "项目特征"))


def _format_table(title: str, rows: list[list[str]], max_rows: int = 80) -> str:
    lines: list[str] = []
    if title:
        lines.append(title)
    # 找表头行（含「项目名称」）
    header_idx = 0
    for i, row in enumerate(rows[:5]):
        if any("项目名称" in c for c in row):
            header_idx = i
            break
    header = rows[header_idx]
    body = rows[header_idx + 1 : header_idx + 1 + max_rows]
    lines.append(" | ".join(header))
    lines.append("-" * min(80, max(12, len(lines[-1]))))
    for row in body:
        # 对齐列数
        padded = row + [""] * max(0, len(header) - len(row))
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


def extract_boq_from_markdown(text: str, *, max_tables: int = 6) -> str:
    """返回可读清单文本；抽不到则空串。"""
    if not text or "<table" not in text.lower():
        return ""

    blocks: list[str] = []
    seen_titles: set[str] = set()
    for m in _TABLE_RE.finditer(text):
        rows = _parse_table(m.group(0))
        if not _is_boq_table(rows):
            continue
        title = _nearby_title(text, m.start())
        # 无邻近标题时仍收录，避免漏附件表
        key = title or f"table@{m.start()}"
        if key in seen_titles:
            continue
        seen_titles.add(key)
        blocks.append(_format_table(title or "工程量清单", rows))
        if len(blocks) >= max_tables:
            break

    return "\n\n".join(blocks).strip()
