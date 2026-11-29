"""DOCX 底层 OOXML 辅助：字体、书签、域代码、行内加粗斜体。"""

from __future__ import annotations

import re

from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor



_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
_next_bookmark_id = 0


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


def _ensure_heading_keep(para) -> None:
    """标题与随后正文同页，减轻「题序落在页末」孤行。"""
    para.paragraph_format.keep_with_next = True
    para.paragraph_format.widow_control = True


def _unpack_section(entry: tuple[Any, ...]) -> tuple[int, str, str | None, str | None]:
    if len(entry) >= 4:
        level, title, content_md, node_id = entry[0], entry[1], entry[2], entry[3]
        return int(level), str(title), content_md, (str(node_id) if node_id else None)
    level, title, content_md = entry[0], entry[1], entry[2]
    return int(level), str(title), content_md, None
