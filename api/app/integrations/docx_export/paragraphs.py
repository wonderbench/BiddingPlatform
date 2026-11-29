"""正文段落、表题与缩进块的格式规则。"""

from __future__ import annotations

import re

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from app.integrations.docx_export.options import DocxExportOptions


# 表题：表1 / 表 1 后接空格与标题；可带外层 **加粗**
_TABLE_CAPTION_RE = re.compile(r"^表\s*\d+\s+\S")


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


def _apply_indented_block_format(para, options: DocxExportOptions) -> None:
    """列表项与四级以下小标题共用：左缩进、无首行缩进、正文行距。"""
    pf = para.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    pf.line_spacing = options.line_height
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Pt(0)
    pf.left_indent = Pt(options.body_font_size_pt * 2)
