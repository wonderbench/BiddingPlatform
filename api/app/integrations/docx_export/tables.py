"""Markdown 表格解析与 DOCX 表格排版。"""

from __future__ import annotations

import re

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Twips

from app.integrations.docx_export.options import _usable_width_twips, DocxExportOptions
from app.integrations.docx_export.paragraphs import _apply_table_cell_paragraph_format
from app.integrations.docx_export.primitives import _add_inline_runs


_TABLE_ROW_RE = re.compile(r"^\|(.+)\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
# 参考格式：表头行高至少 1.0cm
_TABLE_HEADER_ROW_HEIGHT_CM = 1.0


def _set_header_row_height(row, height_cm: float = _TABLE_HEADER_ROW_HEIGHT_CM) -> None:
    """表头行高：至少 height_cm（参考格式默认 1.0cm）。"""
    row.height = Cm(height_cm)
    row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST


def _is_table_block(block: str) -> bool:
    lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
    if len(lines) < 2:
        return False
    return bool(_TABLE_ROW_RE.match(lines[0])) and any(
        _TABLE_SEP_RE.match(ln) or _TABLE_ROW_RE.match(ln) for ln in lines[1:]
    )


def _parse_table_rows(block: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in block.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if _TABLE_SEP_RE.match(stripped):
            continue
        match = _TABLE_ROW_RE.match(stripped)
        if not match:
            continue
        cells = [c.strip() for c in match.group(1).split("|")]
        rows.append(cells)
    return rows


def _shade_cell(cell, hex_color: str) -> None:
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), hex_color)
    shading.set(qn("w:val"), "clear")
    cell._tc.get_or_add_tcPr().append(shading)


def _border_el(edge: str, pt: float) -> OxmlElement:
    el = OxmlElement(f"w:{edge}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(max(1, int(round(pt * 8)))))
    el.set(qn("w:space"), "0")
    el.set(qn("w:color"), "000000")
    return el


def _set_cell_borders(
    cell,
    *,
    top_pt: float,
    bottom_pt: float,
    left_pt: float,
    right_pt: float,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:tcBorders"))
    if existing is not None:
        tc_pr.remove(existing)
    borders = OxmlElement("w:tcBorders")
    borders.append(_border_el("top", top_pt))
    borders.append(_border_el("left", left_pt))
    borders.append(_border_el("bottom", bottom_pt))
    borders.append(_border_el("right", right_pt))
    tc_pr.append(borders)


def _set_table_fixed_layout(table, widths_twips: list[int]) -> None:
    """关闭自动均分：同步 tblGrid + 单元格宽度，避免 Word 仍按均分网格排版。"""
    tbl = table._tbl
    tbl_pr = tbl.tblPr if tbl.tblPr is not None else OxmlElement("w:tblPr")
    if tbl.tblPr is None:
        tbl.insert(0, tbl_pr)
    layout = tbl_pr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tbl_pr.append(layout)
    layout.set(qn("w:type"), "fixed")

    total = sum(widths_twips) if widths_twips else 0
    if total > 0:
        tbl_w = tbl_pr.find(qn("w:tblW"))
        if tbl_w is None:
            tbl_w = OxmlElement("w:tblW")
            tbl_pr.append(tbl_w)
        tbl_w.set(qn("w:type"), "dxa")
        tbl_w.set(qn("w:w"), str(total))

    # 重写 gridCol，与 cell.width 一致
    existing_grid = tbl.find(qn("w:tblGrid"))
    grid = OxmlElement("w:tblGrid")
    for w in widths_twips:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(int(w)))
        grid.append(col)
    if existing_grid is not None:
        existing_grid.addnext(grid)
        tbl.remove(existing_grid)
    else:
        tbl_pr.addnext(grid)

    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            if idx >= len(widths_twips):
                break
            cell.width = Twips(widths_twips[idx])


def _set_repeat_header_row(row) -> None:
    tr = row._tr
    tr_pr = tr.get_or_add_trPr()
    if tr_pr.find(qn("w:tblHeader")) is None:
        tr_pr.append(OxmlElement("w:tblHeader"))


def _row_fill(options: DocxExportOptions, r_idx: int) -> str | None:
    if r_idx == 0:
        return options.table_header_fill
    if r_idx % 2 == 1:
        return options.table_odd_row_fill
    return options.table_even_row_fill


def _add_markdown_table(
    doc: Document,
    block: str,
    *,
    options: DocxExportOptions,
) -> None:
    rows = _parse_table_rows(block)
    if not rows:
        return
    cols = max(len(r) for r in rows)
    nrows = len(rows)
    table = doc.add_table(rows=nrows, cols=cols)
    table.style = "Table Grid"
    usable = _usable_width_twips(options)
    col_w = max(usable // cols, 200)
    _set_table_fixed_layout(table, [col_w] * cols)
    outer = options.table_outer_border_pt
    inner = options.table_inner_border_pt
    for r_idx, row in enumerate(rows):
        for c_idx in range(cols):
            text = row[c_idx] if c_idx < len(row) else ""
            cell = table.rows[r_idx].cells[c_idx]
            cell.text = ""
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            para = cell.paragraphs[0]
            _apply_table_cell_paragraph_format(para)
            _add_inline_runs(
                para,
                text,
                font_cn=options.font_cn,
                font_en=options.font_en,
                size_pt=options.table_font_size_pt,
            )
            _set_cell_borders(
                cell,
                top_pt=outer if r_idx == 0 else inner,
                bottom_pt=outer if r_idx == nrows - 1 else inner,
                left_pt=outer if c_idx == 0 else inner,
                right_pt=outer if c_idx == cols - 1 else inner,
            )
            fill = _row_fill(options, r_idx)
            if fill:
                _shade_cell(cell, fill)
            if r_idx == 0:
                for run in para.runs:
                    run.bold = True
    _set_header_row_height(table.rows[0])
    _set_repeat_header_row(table.rows[0])
