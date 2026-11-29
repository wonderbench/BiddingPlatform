"""章节正文 Markdown 块（段落、列表、标题、表格、图片）转 DOCX。"""

from __future__ import annotations

import re

from docx import Document
from docx.enum.text import WD_BREAK

from app.domains.export.split import strip_heading_number_prefix
from app.integrations.docx_export.headings import (
    _add_md_heading,
    _HEADING_RE,
    _headings_are_duplicate,
)
from app.integrations.docx_export.images import _try_add_picture
from app.integrations.docx_export.options import DocxExportOptions, ImagePathResolver
from app.integrations.docx_export.paragraphs import (
    _apply_body_paragraph_format,
    _apply_indented_block_format,
    _apply_table_caption_format,
    _apply_table_following_half_line,
    _is_body_subtitle_line,
    _is_table_caption_line,
    _strip_outer_md_bold,
)
from app.integrations.docx_export.primitives import _add_inline_runs
from app.integrations.docx_export.tables import _add_markdown_table, _is_table_block, _TABLE_ROW_RE


_UL_RE = re.compile(r"^[-*]\s+(.*)$")
_OL_RE = re.compile(r"^(\d+)\.\s+(.*)$")
_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$")


def _is_block_boundary(stripped: str) -> bool:
    return bool(
        not stripped
        or _HEADING_RE.match(stripped)
        or _UL_RE.match(stripped)
        or _OL_RE.match(stripped)
        or _IMAGE_LINE_RE.match(stripped)
        or _TABLE_ROW_RE.match(stripped)
    )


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
