"""标题处理：重复标题去重、标题样式、章节标题与前置标题。"""

from __future__ import annotations

import re

from difflib import SequenceMatcher

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.shared import Pt

from app.integrations.docx_export.options import _ALIGN_MAP, DocxExportOptions
from app.integrations.docx_export.paragraphs import _apply_indented_block_format
from app.integrations.docx_export.primitives import (
    _ensure_heading_keep,
    _set_run_fonts,
    _set_style_fonts,
)


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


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
