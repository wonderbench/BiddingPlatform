"""将项目标题、目录顺序与章节 Markdown 组装为正式标书 DOCX。"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from difflib import SequenceMatcher
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from io import BytesIO
from uuid import uuid4

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_ROW_HEIGHT_RULE, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.image.image import Image
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor, Twips

from app.domains.export.split import strip_heading_number_prefix

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^[-*]\s+(.*)$")
_OL_RE = re.compile(r"^(\d+)\.\s+(.*)$")
_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$")
_TABLE_ROW_RE = re.compile(r"^\|(.+)\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
# 表题：表1 / 表 1 后接空格与标题；可带外层 **加粗**
_TABLE_CAPTION_RE = re.compile(r"^表\s*\d+\s+\S")
# 参考格式：表头行高至少 1.0cm
_TABLE_HEADER_ROW_HEIGHT_CM = 1.0
_BLIND_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司|集团)"
)
_BLIND_HINT_RE = re.compile(
    r"(投标人|我公司|本公司|我单位|联系人|电话|手机|邮箱|地址|统一社会信用代码)"
)

ImagePathResolver = Callable[[str], Path | None]

_next_bookmark_id = 0

# A4 / Letter（EMU）；python-docx 默认 Letter，须显式改写
_PAPER_TWIPS = {
    "a4": (11906, 16838),  # 210mm × 297mm
    "letter": (12240, 15840),
}

_ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
}


@dataclass(frozen=True)
class DocxExportOptions:
    """integrations 侧排版参数（与域 DTO 解耦，避免反向依赖）。"""

    paper_size: str = "a4"
    font_cn: str = "宋体"
    font_en: str = "Times New Roman"
    body_font_size_pt: float = 12
    line_height: float = 1.25
    margin_mm: float = 25
    margin_top_mm: float = 25
    margin_bottom_mm: float = 25
    margin_left_mm: float = 25
    margin_right_mm: float = 25
    header_distance_mm: float = 20
    footer_distance_mm: float = 20
    page_numbers: bool = True
    page_number_align: str = "center"
    page_number_format: str = "numeric"
    include_static_toc: bool = True
    toc_mode: str | None = None
    toc_max_level: int = 3
    toc_leader: str = "dots"
    header_text: str | None = None
    header_background_path: Path | None = None
    blind_mode: bool = False
    # (font_cn, size_pt, align) — h1/h2/h3
    heading_h1: tuple[str, float, str] = ("黑体", 14.0, "center")
    heading_h2: tuple[str, float, str] = ("黑体", 12.0, "left")
    heading_h3: tuple[str, float, str] = ("黑体", 12.0, "left")
    table_outer_border_pt: float = 0.5
    table_inner_border_pt: float = 0.5
    table_header_fill: str | None = None
    table_odd_row_fill: str | None = None
    table_even_row_fill: str | None = None
    table_font_size_pt: float = 10.5
    include_score_index: bool = True
    chapter_section_break: bool = True
    cover_enabled: bool = False
    # 分册升格后：正文短行加粗小标题按所属二级目录编「1、 2、」
    number_body_subtitles: bool = False


def _outline_bookmark_name(node_id: str) -> str:
    safe = "".join(ch for ch in str(node_id) if ch.isalnum() or ch == "_")
    return f"outline_{safe}"[:40]


def _alloc_bookmark_id() -> int:
    global _next_bookmark_id  # noqa: PLW0603
    _next_bookmark_id += 1
    return _next_bookmark_id


def _reset_bookmark_ids() -> None:
    global _next_bookmark_id  # noqa: PLW0603
    _next_bookmark_id = 0


def _set_run_fonts(run, font_cn: str, font_en: str, size_pt: float | None = None) -> None:
    run.font.name = font_en
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:ascii"), font_en)
    r_fonts.set(qn("w:hAnsi"), font_en)
    r_fonts.set(qn("w:eastAsia"), font_cn)
    lang = r_pr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        r_pr.append(lang)
    lang.set(qn("w:eastAsia"), "zh-CN")


def _set_style_fonts(
    style,
    font_cn: str,
    font_en: str,
    size_pt: float | None = None,
    *,
    color_black: bool = True,
) -> None:
    style.font.name = font_en
    if size_pt is not None:
        style.font.size = Pt(size_pt)
    if color_black:
        style.font.color.rgb = RGBColor(0, 0, 0)
    r_pr = style._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:ascii"), font_en)
    r_fonts.set(qn("w:hAnsi"), font_en)
    r_fonts.set(qn("w:eastAsia"), font_cn)
    lang = r_pr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        r_pr.append(lang)
    lang.set(qn("w:eastAsia"), "zh-CN")


def _add_bookmark_to_paragraph(paragraph, bookmark_name: str) -> None:
    bid = _alloc_bookmark_id()
    if paragraph.runs:
        anchor = paragraph.runs[0]._r
    else:
        anchor = paragraph.add_run()._r
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bid))
    start.set(qn("w:name"), bookmark_name)
    anchor.addprevious(start)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bid))
    anchor.addnext(end)


def _add_field(paragraph, instr: str, placeholder: str = "1") -> None:
    run_begin = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run_begin._r.append(fld_begin)

    run_instr = paragraph.add_run()
    el = OxmlElement("w:instrText")
    el.set(qn("xml:space"), "preserve")
    el.text = instr
    run_instr._r.append(el)

    run_sep = paragraph.add_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run_sep._r.append(fld_sep)

    run_result = paragraph.add_run(placeholder)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run_result._r.append(fld_end)


def _add_pageref_field(paragraph, bookmark_name: str) -> None:
    _add_field(paragraph, f" PAGEREF {bookmark_name} \\h ", "—")


def _add_page_number_field(paragraph) -> None:
    _add_field(paragraph, " PAGE ", "1")


def _add_inline_runs(
    paragraph,
    text: str,
    *,
    font_cn: str,
    font_en: str,
    size_pt: float | None = None,
) -> None:
    pos = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > pos:
            run = paragraph.add_run(text[pos : match.start()])
            _set_run_fonts(run, font_cn, font_en, size_pt)
        token = match.group(0)
        if token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
        elif token.startswith("*") and token.endswith("*"):
            run = paragraph.add_run(token[1:-1])
            run.italic = True
        else:
            run = paragraph.add_run(token)
        _set_run_fonts(run, font_cn, font_en, size_pt)
        pos = match.end()
    if pos < len(text):
        run = paragraph.add_run(text[pos:])
        _set_run_fonts(run, font_cn, font_en, size_pt)


def _apply_body_paragraph_format(para, options: DocxExportOptions) -> None:
    pf = para.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = options.line_height
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    # 2 字符首行缩进：中文排版惯例约为字号×2（无独立 API 字段）
    pf.first_line_indent = Pt(options.body_font_size_pt * 2)


def _apply_table_following_half_line(para) -> None:
    """表后首个普通段或列表段段前加 0.5 行，不插入空白段。"""
    p_pr = para._p.get_or_add_pPr()
    spacing = p_pr.find(qn("w:spacing"))
    if spacing is None:
        spacing = OxmlElement("w:spacing")
        p_pr.append(spacing)
    spacing.set(qn("w:beforeLines"), "50")


def _strip_outer_md_bold(text: str) -> str:
    """去掉整段外层 **…**，便于识别表题。"""
    stripped = text.strip()
    if (
        stripped.startswith("**")
        and stripped.endswith("**")
        and len(stripped) > 4
        and stripped.count("**") == 2
    ):
        return stripped[2:-2].strip()
    return stripped


def _is_table_caption_line(text: str) -> bool:
    """是否为表题行（表N + 标题）；排除正文里顺带提到「表1」的长句。"""
    plain = _strip_outer_md_bold(text)
    if not _TABLE_CAPTION_RE.match(plain):
        return False
    # 表题通常较短；过长更像正文叙述
    return len(plain) <= 80


def _is_body_subtitle_line(text: str) -> bool:
    """短行整段加粗（**短标题**）：正文小标题，左对齐+首行缩进，非表题居中。"""
    stripped = text.strip()
    if (
        not stripped.startswith("**")
        or not stripped.endswith("**")
        or len(stripped) <= 4
        or stripped.count("**") != 2
    ):
        return False
    plain = stripped[2:-2].strip()
    if not plain or len(plain) > 40:
        return False
    # 表题走居中样式，不按正文小标题处理
    if _is_table_caption_line(stripped):
        return False
    return True


def _apply_table_caption_format(para, options: DocxExportOptions) -> None:
    """表题：居中、无缩进、正文行距（对齐参考格式1）。"""
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = options.line_height
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Pt(0)
    pf.left_indent = Pt(0)


def _apply_table_cell_paragraph_format(para) -> None:
    """表格单元格：居中、单倍行距、无缩进。"""
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Pt(0)
    pf.left_indent = Pt(0)


def _set_header_row_height(row, height_cm: float = _TABLE_HEADER_ROW_HEIGHT_CM) -> None:
    """表头行高：至少 height_cm（参考格式默认 1.0cm）。"""
    row.height = Cm(height_cm)
    row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST


def _apply_indented_block_format(para, options: DocxExportOptions) -> None:
    """列表项与四级以下小标题共用：左缩进、无首行缩进、正文行距。"""
    pf = para.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = options.line_height
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Pt(0)
    pf.left_indent = Pt(options.body_font_size_pt * 2)


def _try_add_picture(
    doc: Document,
    url: str,
    alt: str,
    *,
    resolve_image: ImagePathResolver | None,
    options: DocxExportOptions,
) -> bool:
    if resolve_image is None:
        return False
    path = resolve_image(url)
    if path is None or not path.is_file():
        return False
    picture = None
    try:
        picture = doc.add_paragraph()
        picture.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        picture.paragraph_format.keep_with_next = True
        max_width = Twips(_usable_width_twips(options))
        try:
            width = min(Image.from_file(str(path)).width, max_width)
        except Exception:  # noqa: BLE001 — 无法读取固有尺寸时以版心上限兜底
            width = max_width
        picture.add_run().add_picture(str(path), width=width)
    except Exception:  # noqa: BLE001 — 坏图不阻断导出
        if picture is not None and picture._element.getparent() is not None:
            picture._element.getparent().remove(picture._element)
        logger.warning("docx embed image failed path=%s", path, exc_info=True)
        return False
    if alt.strip():
        cap = doc.add_paragraph()
        cap.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.paragraph_format.first_line_indent = Pt(0)
        cap.paragraph_format.left_indent = Pt(0)
        cap.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        cap.paragraph_format.line_spacing = options.line_height
        run = cap.add_run(alt.strip())
        run.italic = False
        _set_run_fonts(run, "宋体", "Times New Roman", 10.5)
    return True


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


def _usable_width_twips(options: DocxExportOptions) -> int:
    """版心宽度（twips）：纸宽 − 左右边距。"""
    paper_w, _ = _PAPER_TWIPS.get(options.paper_size, _PAPER_TWIPS["a4"])
    left = int(options.margin_left_mm * 56.7)
    right = int(options.margin_right_mm * 56.7)
    return max(paper_w - left - right, 2000)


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


def _is_block_boundary(stripped: str) -> bool:
    return bool(
        not stripped
        or _HEADING_RE.match(stripped)
        or _UL_RE.match(stripped)
        or _OL_RE.match(stripped)
        or _IMAGE_LINE_RE.match(stripped)
        or _TABLE_ROW_RE.match(stripped)
    )


def _add_md_heading(doc: Document, title: str, level: int, *, options: DocxExportOptions) -> None:
    """正文内 ATX：一律无大纲级别（避免 TOC 域收录），仅视觉加粗。

    大纲树节点标题仍由 build_project_docx 调用 add_heading 写入。
    """
    if level <= 1:
        font_cn, size_pt, align = options.heading_h1
    elif level == 2:
        font_cn, size_pt, align = options.heading_h2
    elif level == 3:
        font_cn, size_pt, align = options.heading_h3
    else:
        font_cn, size_pt, align = ("黑体", options.body_font_size_pt, "left")
    para = doc.add_paragraph()
    run = para.add_run(title)
    run.bold = True
    _set_run_fonts(run, font_cn, options.font_en, size_pt)
    pf = para.paragraph_format
    pf.alignment = _ALIGN_MAP.get(align, WD_ALIGN_PARAGRAPH.LEFT)
    if level >= 4:
        _apply_indented_block_format(para, options)
    else:
        pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        pf.line_spacing = options.line_height
    _ensure_heading_keep(para)


def _add_body_block(
    doc: Document,
    block: str,
    *,
    resolve_image: ImagePathResolver | None = None,
    options: DocxExportOptions,
    subtitle_seq: list[int] | None = None,
    section_title: str | None = None,
    table_preceding: bool = False,
) -> None:
    if _is_table_block(block):
        _add_markdown_table(doc, block, options=options)
        return

    lines = block.split("\n")
    i = 0
    apply_table_spacing = table_preceding
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            level = min(len(heading.group(1)), 9)
            title = heading.group(2).strip()
            if section_title and _headings_are_duplicate(section_title, title):
                i += 1
                continue
            _add_md_heading(doc, title, level, options=options)
            apply_table_spacing = False
            i += 1
            continue

        image = _IMAGE_LINE_RE.match(stripped)
        if image:
            alt = image.group(1)
            url = image.group(2).strip()
            if not _try_add_picture(
                doc, url, alt, resolve_image=resolve_image, options=options
            ):
                label = alt.strip() or url
                para = doc.add_paragraph()
                _apply_body_paragraph_format(para, options)
                _add_inline_runs(
                    para,
                    f"[图片：{label}]",
                    font_cn=options.font_cn,
                    font_en=options.font_en,
                    size_pt=options.body_font_size_pt,
                )
            apply_table_spacing = False
            i += 1
            continue

        ul = _UL_RE.match(stripped)
        if ul:
            para = doc.add_paragraph()
            _apply_indented_block_format(para, options)
            if apply_table_spacing:
                _apply_table_following_half_line(para)
                apply_table_spacing = False
            _add_inline_runs(
                para,
                f"• {ul.group(1).strip()}",
                font_cn=options.font_cn,
                font_en=options.font_en,
                size_pt=options.body_font_size_pt,
            )
            i += 1
            continue

        ol = _OL_RE.match(stripped)
        if ol:
            # 保留 Markdown 源编号，避免全文共用 List Number 累加
            para = doc.add_paragraph()
            _apply_indented_block_format(para, options)
            if apply_table_spacing:
                _apply_table_following_half_line(para)
                apply_table_spacing = False
            _add_inline_runs(
                para,
                f"{ol.group(1)}. {ol.group(2).strip()}",
                font_cn=options.font_cn,
                font_en=options.font_en,
                size_pt=options.body_font_size_pt,
            )
            i += 1
            continue

        para_lines: list[str] = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if _is_block_boundary(nxt):
                break
            para_lines.append(nxt)
            i += 1

        is_caption = len(para_lines) == 1 and _is_table_caption_line(para_lines[0])
        is_subtitle = (
            len(para_lines) == 1
            and not is_caption
            and _is_body_subtitle_line(para_lines[0])
        )
        if (
            is_subtitle
            and section_title
            and _headings_are_duplicate(
                section_title, _strip_outer_md_bold(para_lines[0])
            )
        ):
            continue
        para = doc.add_paragraph()
        if is_caption:
            _apply_table_caption_format(para, options)
        else:
            # 正文小标题与普通段：左对齐 + 首行缩进 2 字
            _apply_body_paragraph_format(para, options)
            if apply_table_spacing and not is_subtitle:
                _apply_table_following_half_line(para)
        apply_table_spacing = False
        for idx, pline in enumerate(para_lines):
            if idx > 0:
                para.add_run().add_break(WD_BREAK.LINE)
            # 表题/正文小标题：去掉外层 ** 后整段加粗
            line_text = (
                _strip_outer_md_bold(pline) if (is_caption or is_subtitle) else pline
            )
            if (
                is_subtitle
                and options.number_body_subtitles
                and subtitle_seq is not None
            ):
                bare = strip_heading_number_prefix(line_text)
                # 稿内已有（一）/1. 等序号时保留，避免自定义分册把「（一）项目概况」改成「1、」
                if bare == line_text.strip():
                    subtitle_seq[0] += 1
                    line_text = f"{subtitle_seq[0]}、 {bare}"
            _add_inline_runs(
                para,
                line_text,
                font_cn=options.font_cn,
                font_en=options.font_en,
                size_pt=options.body_font_size_pt,
            )
        if is_caption or is_subtitle:
            for run in para.runs:
                run.bold = True


def _add_body_paragraphs(
    doc: Document,
    content_md: str,
    *,
    resolve_image: ImagePathResolver | None = None,
    options: DocxExportOptions,
    subtitle_seq: list[int] | None = None,
    section_title: str | None = None,
) -> None:
    text = content_md.strip()
    if not text:
        return
    previous_was_table = False
    for block in text.split("\n\n"):
        paragraph = block.strip()
        if paragraph:
            is_table = _is_table_block(paragraph)
            _add_body_block(
                doc,
                paragraph,
                resolve_image=resolve_image,
                options=options,
                subtitle_seq=subtitle_seq,
                section_title=section_title,
                table_preceding=previous_was_table,
            )
            previous_was_table = is_table


def _normalize_heading_compare(text: str) -> str:
    """标题比对：去空白、序号前缀与冒号等标点（目录「第三阶段：…」对正文「第三阶段 …」）。"""
    s = re.sub(r"\s+", "", (text or "").strip())
    s = s.replace("日历天", "天")
    while True:
        nxt = re.sub(r"^[0-9]+(\.[0-9]+)*[\.、．]?", "", s)
        nxt = re.sub(r"^[（(]?[一二三四五六七八九十百千]+[)）]?[、．.]?", "", nxt)
        nxt = re.sub(r"^第[一二三四五六七八九十百千0-9]+[章节条款项][、．.]?", "", nxt)
        if nxt == s:
            break
        s = nxt
    return re.sub(r"[：:、，,。.；;！!？?（）()\[\]【】“”\"']", "", s)


def _heading_number_key(text: str) -> str | None:
    s = (text or "").strip()
    m = re.match(r"^(\d+)[\\.、．]", s)
    if m:
        return f"n:{m.group(1)}"
    m = re.match(r"^[（(]([一二三四五六七八九十百千0-9]+)[)）]", s)
    if m:
        return f"cn:{m.group(1)}"
    return None


def _heading_slot_key(text: str) -> str | None:
    """同一槽位的近义改写（难点三 / 重点二 / 第三阶段）视为重题。"""
    s = text or ""
    m = re.search(r"难点([一二三四五六七八九十0-9]+)", s)
    if m:
        return f"hard:{m.group(1)}"
    m = re.search(r"重点([一二三四五六七八九十0-9]+)", s)
    if m:
        return f"focus:{m.group(1)}"
    m = re.search(r"第([一二三四五六七八九十0-9]+)阶段", s)
    if m:
        return f"stage:{m.group(1)}"
    return None


def _headings_are_duplicate(section_title: str, body_title: str) -> bool:
    """目录标题与正文小标题是否同题或近义重题（如混杂/并存）。"""
    a = _normalize_heading_compare(section_title)
    b = _normalize_heading_compare(body_title)
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) >= 8 and (a in b or b in a):
        return True
    sa, sb = _heading_slot_key(section_title), _heading_slot_key(body_title)
    if sa and sb and sa == sb:
        return True
    ka, kb = _heading_number_key(section_title), _heading_number_key(body_title)
    # 短标题（路基工程/路面工程）同序号仍可能只是相邻条目，不按近义折叠
    if ka and kb and ka == kb and min(len(a), len(b)) >= 10:
        return SequenceMatcher(None, a, b).ratio() >= 0.58
    return False


def _first_line_heading_title(first_line: str) -> str | None:
    """正文首行若是 ATX 或整行 **小标题**，返回标题文案。"""
    stripped = first_line.strip()
    match = _HEADING_RE.match(stripped)
    if match:
        return match.group(2).strip()
    if (
        stripped.startswith("**")
        and stripped.endswith("**")
        and stripped.count("**") == 2
        and 4 < len(stripped) <= 80
    ):
        return stripped[2:-2].strip() or None
    return None


def _strip_leading_duplicate_heading(content_md: str, section_title: str) -> str:
    """剥掉正文开头与目录节点同文的 ATX / **标题**（可连续多行）。"""
    text = (content_md or "").lstrip("\ufeff").lstrip()
    if not text or not (section_title or "").strip():
        return content_md or ""
    while text:
        first = text.split("\n", 1)[0]
        body_title = _first_line_heading_title(first)
        if not body_title or not _headings_are_duplicate(section_title, body_title):
            break
        text = text.split("\n", 1)[1].lstrip("\n") if "\n" in text else ""
    return text


def _sanitize_blind_text(text: str) -> str:
    out = _BLIND_ORG_RE.sub("【已隐去】", text)
    return _BLIND_HINT_RE.sub("【已隐去】", out)


def _ensure_heading_keep(para) -> None:
    """标题与随后正文同页，减轻「题序落在页末」孤行。"""
    para.paragraph_format.keep_with_next = True
    para.paragraph_format.widow_control = True


def _apply_heading_level_style(
    style,
    font_cn: str,
    font_en: str,
    size_pt: float,
    align: str,
    *,
    line_height: float = 1.5,
) -> None:
    _set_style_fonts(style, font_cn, font_en, size_pt, color_black=True)
    style.font.bold = True
    style.paragraph_format.alignment = _ALIGN_MAP.get(align, WD_ALIGN_PARAGRAPH.LEFT)
    # 与参考稿一致：标题多倍行距跟随正文 line_height（自定义配置为 1.5）
    style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    style.paragraph_format.line_spacing = line_height
    # 段前/段后各 0.5 行 ≈ 0.5 × 字号
    half = Pt(size_pt * 0.5)
    style.paragraph_format.space_before = half
    style.paragraph_format.space_after = half
    style.paragraph_format.keep_with_next = True


def _configure_section_page(section, options: DocxExportOptions) -> None:
    w_tw, h_tw = _PAPER_TWIPS.get(options.paper_size, _PAPER_TWIPS["a4"])
    section.page_width = Twips(w_tw)
    section.page_height = Twips(h_tw)
    section.top_margin = Mm(options.margin_top_mm)
    section.bottom_margin = Mm(options.margin_bottom_mm)
    section.left_margin = Mm(options.margin_left_mm)
    section.right_margin = Mm(options.margin_right_mm)
    section.header_distance = Mm(options.header_distance_mm)
    section.footer_distance = Mm(options.footer_distance_mm)


def _write_footer_page_number(section, options: DocxExportOptions, *, link_previous: bool) -> None:
    footer = section.footer
    footer.is_linked_to_previous = link_previous
    if link_previous:
        return
    footer_para = footer.paragraphs[0]
    footer_para.text = ""
    footer_para.alignment = _ALIGN_MAP.get(
        options.page_number_align, WD_ALIGN_PARAGRAPH.CENTER
    )
    if not options.page_numbers:
        return
    if options.page_number_format == "cn_page":
        prefix = footer_para.add_run("第")
        _set_run_fonts(prefix, options.font_cn, options.font_en, 9)
        _add_page_number_field(footer_para)
        suffix = footer_para.add_run("页")
        _set_run_fonts(suffix, options.font_cn, options.font_en, 9)
    else:
        _add_page_number_field(footer_para)
    for run in footer_para.runs:
        _set_run_fonts(run, options.font_cn, options.font_en, 9)


def _write_section_header(
    section,
    text: str | None,
    options: DocxExportOptions,
    *,
    link_previous: bool,
    include_background: bool = True,
) -> None:
    header = section.header
    header.is_linked_to_previous = link_previous
    if link_previous:
        return
    header_para = header.paragraphs[0]
    header_para.text = ""
    header_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    content = (text or "").strip()
    if options.blind_mode:
        content = ""
    elif not content and options.header_text:
        content = options.header_text.strip()
    if content:
        run = header_para.add_run(content)
        # 页眉：宋体小5号
        _set_run_fonts(run, options.font_cn, options.font_en, 9)
    if include_background and not options.blind_mode and options.header_background_path:
        background_para = header.add_paragraph()
        background_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        inline = background_para.add_run().add_picture(
            str(options.header_background_path),
            width=section.page_width,
            height=section.page_height,
        )._inline
        anchor = inline
        anchor.tag = qn("wp:anchor")
        for name, value in {
            "distT": "0",
            "distB": "0",
            "distL": "0",
            "distR": "0",
            "simplePos": "0",
            "relativeHeight": "0",
            "behindDoc": "1",
            "locked": "0",
            "layoutInCell": "0",
            "allowOverlap": "1",
        }.items():
            anchor.set(name, value)
        simple_pos = OxmlElement("wp:simplePos")
        simple_pos.set("x", "0")
        simple_pos.set("y", "0")
        pos_h = OxmlElement("wp:positionH")
        pos_h.set("relativeFrom", "page")
        align_h = OxmlElement("wp:align")
        align_h.text = "center"
        pos_h.append(align_h)
        pos_v = OxmlElement("wp:positionV")
        pos_v.set("relativeFrom", "page")
        align_v = OxmlElement("wp:align")
        align_v.text = "center"
        pos_v.append(align_v)
        anchor.insert(0, simple_pos)
        anchor.insert(1, pos_h)
        anchor.insert(2, pos_v)
        anchor.insert(3, OxmlElement("wp:wrapNone"))


def _apply_document_styles(doc: Document, options: DocxExportOptions) -> None:
    font = options.font_cn
    font_en = options.font_en
    body_pt = options.body_font_size_pt
    _set_style_fonts(doc.styles["Normal"], font, font_en, body_pt, color_black=True)
    normal_pf = doc.styles["Normal"].paragraph_format
    normal_pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    normal_pf.line_spacing = options.line_height
    normal_pf.space_before = Pt(0)
    normal_pf.space_after = Pt(0)

    for style_name, heading in (
        ("Heading 1", options.heading_h1),
        ("Heading 2", options.heading_h2),
        ("Heading 3", options.heading_h3),
    ):
        if style_name in doc.styles:
            _apply_heading_level_style(
                doc.styles[style_name],
                heading[0],
                font_en,
                heading[1],
                heading[2],
                line_height=options.line_height,
            )

    # Title / H4+：黑色正式样式，避免主题蓝
    if "Title" in doc.styles:
        _set_style_fonts(doc.styles["Title"], "黑体", font_en, 16, color_black=True)
        doc.styles["Title"].font.bold = True
    for style_name, size in (("Heading 4", body_pt), ("Heading 5", body_pt)):
        if style_name in doc.styles:
            _set_style_fonts(doc.styles[style_name], "黑体", font_en, size, color_black=True)

    for level in range(1, 10):
        style_name = f"TOC {level}"
        if style_name not in doc.styles:
            doc.styles.add_style(style_name, WD_STYLE_TYPE.PARAGRAPH)
        _set_style_fonts(doc.styles[style_name], font, font_en, body_pt, color_black=True)

    section = doc.sections[0]
    _configure_section_page(section, options)
    _write_section_header(section, options.header_text, options, link_previous=False, include_background=False)
    _write_footer_page_number(section, options, link_previous=False)


def _add_front_matter_title(
    doc: Document,
    text: str,
    *,
    options: DocxExportOptions,
    page_break_before: bool = False,
):
    """前置换页标题：视觉对齐 H1，但不设大纲级别，避免 TOC 域收录自身。"""
    para = doc.add_paragraph()
    run = para.add_run(text)
    run.bold = True
    font_cn, size_pt, align = options.heading_h1
    _set_run_fonts(run, font_cn, options.font_en, size_pt)
    pf = para.paragraph_format
    pf.alignment = _ALIGN_MAP.get(align, WD_ALIGN_PARAGRAPH.CENTER)
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = options.line_height
    half = Pt(size_pt * 0.5)
    pf.space_before = half
    pf.space_after = half
    # 用段前分页替代独立 page_break 段，便于 keep_with_next 粘住后随表格
    if page_break_before:
        pf.page_break_before = True
    _ensure_heading_keep(para)
    return para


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


def _unpack_section(entry: tuple[Any, ...]) -> tuple[int, str, str | None, str | None]:
    if len(entry) >= 4:
        level, title, content_md, node_id = entry[0], entry[1], entry[2], entry[3]
        return int(level), str(title), content_md, (str(node_id) if node_id else None)
    level, title, content_md = entry[0], entry[1], entry[2]
    return int(level), str(title), content_md, None


def _add_document_chapter_title(
    doc: Document,
    title: str,
    *,
    options: DocxExportOptions,
):
    """分册章题：居中加粗段落，使用 H1 字号/字体，但不设 Word 大纲级别。"""
    para = doc.add_paragraph()
    run = para.add_run(title)
    run.bold = True
    font_cn, size_pt, _align = options.heading_h1
    # 章题固定居中；字号/字体跟随 heading_h1（自定义预设多为宋体 16）
    _set_run_fonts(run, font_cn or options.font_cn, options.font_en, size_pt or 16.0)
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = options.line_height
    half = Pt((size_pt or 16.0) * 0.5)
    pf.space_before = half
    pf.space_after = half
    pf.first_line_indent = Pt(0)
    _ensure_heading_keep(para)
    return para


def _start_chapter_section(doc: Document, chapter_title: str, options: DocxExportOptions) -> None:
    """一级章另起一节：页眉=章名（暗标空），页脚链接前节以续页码。"""
    section = doc.add_section(WD_SECTION.NEW_PAGE)
    _configure_section_page(section, options)
    _write_section_header(section, chapter_title, options, link_previous=False)
    _write_footer_page_number(section, options, link_previous=True)


def build_project_docx(
    project_title: str,
    sections: list[tuple[int, str, str | None] | tuple[int, str, str | None, str | None]],
    *,
    blind_mode: bool = False,
    score_index_rows: list[dict[str, Any]] | None = None,
    resolve_image: ImagePathResolver | None = None,
    options: DocxExportOptions | None = None,
) -> Document:
    """sections: (outline_level, title, optional content_md[, optional outline_node_id])."""
    opts = options or DocxExportOptions(blind_mode=blind_mode)
    if blind_mode:
        opts = DocxExportOptions(
            paper_size=opts.paper_size,
            font_cn=opts.font_cn,
            font_en=opts.font_en,
            body_font_size_pt=opts.body_font_size_pt,
            line_height=opts.line_height,
            margin_mm=opts.margin_mm,
            margin_top_mm=opts.margin_top_mm,
            margin_bottom_mm=opts.margin_bottom_mm,
            margin_left_mm=opts.margin_left_mm,
            margin_right_mm=opts.margin_right_mm,
            header_distance_mm=opts.header_distance_mm,
            footer_distance_mm=opts.footer_distance_mm,
            page_numbers=opts.page_numbers,
            page_number_align=opts.page_number_align,
            page_number_format=opts.page_number_format,
            include_static_toc=opts.include_static_toc,
            toc_mode=opts.toc_mode,
            toc_max_level=opts.toc_max_level,
            toc_leader=opts.toc_leader,
            header_text=None,
            header_background_path=None,
            blind_mode=True,
            heading_h1=opts.heading_h1,
            heading_h2=opts.heading_h2,
            heading_h3=opts.heading_h3,
            table_outer_border_pt=opts.table_outer_border_pt,
            table_inner_border_pt=opts.table_inner_border_pt,
            table_header_fill=None,
            table_odd_row_fill=None,
            table_even_row_fill=None,
            table_font_size_pt=opts.table_font_size_pt,
            include_score_index=opts.include_score_index,
            chapter_section_break=False,
            cover_enabled=opts.cover_enabled,
            number_body_subtitles=opts.number_body_subtitles,
        )

    _reset_bookmark_ids()
    doc = Document()
    _apply_document_styles(doc, opts)
    toc_mode = opts.toc_mode or ("word_field" if opts.include_static_toc else "none")

    if opts.cover_enabled:
        if opts.blind_mode:
            doc.add_heading("投标文件", level=0)
        else:
            doc.add_heading(project_title.strip() or "投标文件", level=0)
        if not opts.chapter_section_break:
            doc.add_page_break()

    if toc_mode == "word_field":
        # 封面后若已有 page_break 则目录不需再断；无封面时目录可顶页
        _add_toc_field(doc, options=opts)
    elif toc_mode == "visible_outline":
        _add_visible_outline(doc, sections, options=opts)

    if score_index_rows:
        # 段前分页 + keep_with_next，避免「标题孤页、表格下页」
        need_break = bool(toc_mode != "none" or opts.cover_enabled)
        _add_score_index_table(
            doc, score_index_rows, options=opts, page_break_before=need_break
        )

    front_matter = bool(opts.cover_enabled or toc_mode != "none" or score_index_rows)
    if opts.header_background_path and front_matter and not opts.chapter_section_break:
        body_section = doc.add_section(WD_SECTION.NEW_PAGE)
        _configure_section_page(body_section, opts)
        _write_section_header(body_section, opts.header_text, opts, link_previous=False)
        _write_footer_page_number(body_section, opts, link_previous=True)
    elif opts.header_background_path and not front_matter:
        _write_section_header(doc.sections[0], opts.header_text, opts, link_previous=False)
    # 无按章分节时，正文前显式分页，避免与前页索引粘连
    if front_matter and not opts.chapter_section_break and not opts.header_background_path:
        doc.add_page_break()

    started_body_section = False
    subtitle_seq = [0]
    for entry in sections:
        level, title, content_md, node_id = _unpack_section(entry)
        heading_text = title.strip() or "未命名"
        if opts.blind_mode:
            heading_text = _sanitize_blind_text(heading_text)
        if opts.number_body_subtitles and level <= 2:
            subtitle_seq[0] = 0

        # level==0：分册提升后的原 L1，写文档章题（无大纲）；其余按提升后级别写 Heading
        if level <= 0:
            heading_para = _add_document_chapter_title(
                doc, heading_text, options=opts
            )
            started_body_section = True
        else:
            heading_level = min(max(level, 1), 9)
            if opts.chapter_section_break and heading_level == 1:
                if started_body_section or front_matter:
                    _start_chapter_section(doc, heading_text, opts)
                else:
                    _write_section_header(
                        doc.sections[0], heading_text, opts, link_previous=False
                    )
                started_body_section = True
            elif heading_level == 1:
                started_body_section = True

            if heading_level <= 3:
                heading_para = doc.add_heading(heading_text, level=heading_level)
            else:
                heading_para = doc.add_paragraph()
                run = heading_para.add_run(heading_text)
                run.bold = True
                _set_run_fonts(run, "黑体", opts.font_en, opts.body_font_size_pt)
                _ensure_heading_keep(heading_para)
            _ensure_heading_keep(heading_para)

        if node_id:
            _add_bookmark_to_paragraph(heading_para, _outline_bookmark_name(node_id))
        if content_md:
            deduped = _strip_leading_duplicate_heading(content_md, heading_text)
            body = _sanitize_blind_text(deduped) if opts.blind_mode else deduped
            _add_body_paragraphs(
                doc,
                body,
                resolve_image=resolve_image,
                options=opts,
                subtitle_seq=subtitle_seq if opts.number_body_subtitles else None,
                section_title=heading_text,
            )
    return doc


def save_docx(doc: Document, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = BytesIO()
    doc.save(buffer)
    tmp_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with tmp_path.open("wb") as fh:
            fh.write(buffer.getvalue())
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
