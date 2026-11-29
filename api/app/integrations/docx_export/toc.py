"""目录域、可见目录与评分索引表。"""

from __future__ import annotations

import re

from typing import Any

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from app.integrations.docx_export.headings import _add_front_matter_title
from app.integrations.docx_export.options import _usable_width_twips, DocxExportOptions
from app.integrations.docx_export.primitives import (
    _add_field,
    _add_inline_runs,
    _add_pageref_field,
    _set_run_fonts,
    _unpack_section,
)
from app.integrations.docx_export.tables import (
    _set_repeat_header_row,
    _set_table_fixed_layout,
    _shade_cell,
)


_BLIND_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司|集团)"
)
_BLIND_HINT_RE = re.compile(
    r"(投标人|我公司|本公司|我单位|联系人|电话|手机|邮箱|地址|统一社会信用代码)"
)


def _sanitize_blind_text(text: str) -> str:
    out = _BLIND_ORG_RE.sub("【已隐去】", text)
    return _BLIND_HINT_RE.sub("【已隐去】", out)


def _apply_toc_leader_styles(doc: Document, *, options: DocxExportOptions) -> None:
    """TOC 域引导线由 TOC1–N 样式的制表位 leader 决定（非 TOC 开关）。"""
    from docx.enum.style import WD_STYLE_TYPE

    leader_map = {"dots": "dot", "dash": "hyphen", "none": "none"}
    leader = leader_map.get((options.toc_leader or "dots").strip().lower(), "dot")
    max_level = max(1, min(int(options.toc_max_level or 3), 9))
    pos = str(_usable_width_twips(options))
    for i in range(1, max_level + 1):
        name = f"TOC {i}"
        try:
            style = doc.styles[name]
        except KeyError:
            # 空白模板常无 TOC1–N；预创建后 Word 更新域会套用
            style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        p_pr = style._element.get_or_add_pPr()
        tabs = p_pr.find(qn("w:tabs"))
        if tabs is None:
            tabs = OxmlElement("w:tabs")
            p_pr.append(tabs)
        for old in list(tabs):
            tabs.remove(old)
        tab = OxmlElement("w:tab")
        tab.set(qn("w:val"), "right")
        tab.set(qn("w:leader"), leader)
        tab.set(qn("w:pos"), pos)
        tabs.append(tab)


def _add_toc_field(doc: Document, *, options: DocxExportOptions) -> None:
    """插入可更新 TOC 域；Word 打开后需「更新域」生成页码。"""
    _add_front_matter_title(doc, "目录", options=options)
    _apply_toc_leader_styles(doc, options=options)
    para = doc.add_paragraph()
    # \\o 大纲级别；\\h 超链接；\\z 隐藏页码于 web；\\u 使用大纲级别
    _add_field(
        para,
        f' TOC \\o "1-{options.toc_max_level}" \\h \\z \\u ',
        "（请在 Word 中右键目录 → 更新域）",
    )
    for run in para.runs:
        _set_run_fonts(run, options.font_cn, options.font_en, options.body_font_size_pt)


def _add_visible_outline(
    doc: Document,
    sections: list[tuple[int, str, str | None] | tuple[int, str, str | None, str | None]],
    *,
    options: DocxExportOptions,
) -> None:
    """写入生成即见的目录快照；不伪造页码，也不收录分册册名。"""
    _add_front_matter_title(doc, "目录", options=options)
    max_level = max(1, int(options.toc_max_level or 3))
    for entry in sections:
        level, title, _content, _node_id = _unpack_section(entry)
        if level <= 0 or level > max_level:
            continue
        para = doc.add_paragraph()
        para.paragraph_format.left_indent = Pt((level - 1) * options.body_font_size_pt * 2)
        para.paragraph_format.first_line_indent = Pt(0)
        para.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        para.paragraph_format.line_spacing = options.line_height
        run = para.add_run(title.strip() or "未命名")
        _set_run_fonts(run, options.font_cn, options.font_en, options.body_font_size_pt)


def _add_score_index_table(
    doc: Document,
    rows: list[dict[str, Any]],
    *,
    options: DocxExportOptions,
    page_break_before: bool = False,
) -> None:
    _add_front_matter_title(
        doc, "评分响应索引表", options=options, page_break_before=page_break_before
    )
    table = doc.add_table(rows=1 + len(rows), cols=4)
    table.style = "Table Grid"
    headers = ("评分项", "分值", "响应章节", "页码")
    # 版心宽度按实际边距；比例 42/10/38/10
    usable = _usable_width_twips(options)
    widths = [int(usable * r) for r in (0.42, 0.10, 0.38, 0.10)]
    _set_table_fixed_layout(table, widths)
    _set_repeat_header_row(table.rows[0])

    for col, label in enumerate(headers):
        cell = table.rows[0].cells[col]
        cell.text = ""
        para = cell.paragraphs[0]
        run = para.add_run(label)
        run.bold = True
        _set_run_fonts(run, options.font_cn, options.font_en, options.table_font_size_pt)
        if options.table_header_fill:
            _shade_cell(cell, options.table_header_fill)
        else:
            _shade_cell(cell, "D9E2F3")

    for row_idx, row in enumerate(rows, start=1):
        name = str(row.get("name") or "")
        points = str(row.get("points") or "")
        chapters = str(row.get("chapters") or "")
        bookmark = row.get("bookmark")
        if options.blind_mode:
            name = _sanitize_blind_text(name)
            chapters = _sanitize_blind_text(chapters)

        cells = table.rows[row_idx].cells
        for col, text in enumerate((name, points, chapters)):
            cells[col].text = ""
            para = cells[col].paragraphs[0]
            _add_inline_runs(
                para,
                text,
                font_cn=options.font_cn,
                font_en=options.font_en,
                size_pt=options.table_font_size_pt,
            )
        page_cell = cells[3]
        page_cell.text = ""
        para = page_cell.paragraphs[0]
        if bookmark:
            _add_pageref_field(para, str(bookmark))
        else:
            run = para.add_run("—")
            _set_run_fonts(run, options.font_cn, options.font_en, options.table_font_size_pt)
        for run in para.runs:
            _set_run_fonts(run, options.font_cn, options.font_en, options.table_font_size_pt)
