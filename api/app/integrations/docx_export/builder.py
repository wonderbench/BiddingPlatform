"""DOCX 组装入口：build_project_docx / save_docx。"""

from __future__ import annotations

import os

from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

from docx import Document
from docx.enum.section import WD_SECTION

from app.integrations.docx_export.body import _add_body_paragraphs
from app.integrations.docx_export.headings import (
    _add_document_chapter_title,
    _strip_leading_duplicate_heading,
)
from app.integrations.docx_export.options import DocxExportOptions, ImagePathResolver
from app.integrations.docx_export.page import (
    _apply_document_styles,
    _configure_section_page,
    _start_chapter_section,
    _write_footer_page_number,
    _write_section_header,
)
from app.integrations.docx_export.primitives import (
    _add_bookmark_to_paragraph,
    _ensure_heading_keep,
    _outline_bookmark_name,
    _reset_bookmark_ids,
    _set_run_fonts,
    _unpack_section,
)
from app.integrations.docx_export.toc import (
    _add_score_index_table,
    _add_toc_field,
    _add_visible_outline,
    _sanitize_blind_text,
)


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
