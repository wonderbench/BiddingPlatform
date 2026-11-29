"""页面设置、页眉页脚、文档样式与章节分节。"""

from __future__ import annotations

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, Twips

from app.integrations.docx_export.headings import _apply_heading_level_style
from app.integrations.docx_export.options import _ALIGN_MAP, _PAPER_TWIPS, DocxExportOptions
from app.integrations.docx_export.primitives import (
    _add_page_number_field,
    _set_run_fonts,
    _set_style_fonts,
)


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


def _start_chapter_section(doc: Document, chapter_title: str, options: DocxExportOptions) -> None:
    """一级章另起一节：页眉=章名（暗标空），页脚链接前节以续页码。"""
    section = doc.add_section(WD_SECTION.NEW_PAGE)
    _configure_section_page(section, options)
    _write_section_header(section, chapter_title, options, link_previous=False)
    _write_footer_page_number(section, options, link_previous=True)
