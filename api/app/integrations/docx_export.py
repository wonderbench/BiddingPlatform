"""将项目标题、目录顺序与章节 Markdown 组装为 DOCX。"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt, RGBColor

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^[-*]\s+(.*)$")
_OL_RE = re.compile(r"^\d+\.\s+(.*)$")
_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$")
_TABLE_ROW_RE = re.compile(r"^\|(.+)\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_BLIND_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司|集团)"
)
_BLIND_HINT_RE = re.compile(
    r"(投标人|我公司|本公司|我单位|联系人|电话|手机|邮箱|地址|统一社会信用代码)"
)

ImagePathResolver = Callable[[str], Path | None]

_next_bookmark_id = 0


@dataclass(frozen=True)
class DocxExportOptions:
    """integrations 侧排版参数（与域 DTO 解耦，避免反向依赖）。"""

    font_cn: str = "宋体"
    body_font_size_pt: float = 12
    line_height: float = 1.5
    margin_mm: float = 25
    page_numbers: bool = True
    include_static_toc: bool = True
    header_text: str | None = None
    blind_mode: bool = False
    # 表格强化：表头浅底
    emphasize_tables: bool = False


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


def _set_run_eastasia_font(run, font_name: str) -> None:
    run.font.name = font_name
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:eastAsia"), font_name)


def _set_style_eastasia_font(style, font_name: str, size_pt: float | None = None) -> None:
    style.font.name = font_name
    if size_pt is not None:
        style.font.size = Pt(size_pt)
    r_pr = style._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:eastAsia"), font_name)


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


def _add_inline_runs(paragraph, text: str, *, font_cn: str | None = None) -> None:
    pos = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > pos:
            run = paragraph.add_run(text[pos : match.start()])
            if font_cn:
                _set_run_eastasia_font(run, font_cn)
        token = match.group(0)
        if token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
        elif token.startswith("*") and token.endswith("*"):
            run = paragraph.add_run(token[1:-1])
            run.italic = True
        else:
            run = paragraph.add_run(token)
        if font_cn:
            _set_run_eastasia_font(run, font_cn)
        pos = match.end()
    if pos < len(text):
        run = paragraph.add_run(text[pos:])
        if font_cn:
            _set_run_eastasia_font(run, font_cn)


def _add_paragraph_with_inline(
    doc: Document,
    text: str,
    style: str | None = None,
    *,
    font_cn: str | None = None,
) -> None:
    para = doc.add_paragraph(style=style)
    _add_inline_runs(para, text, font_cn=font_cn)


def _try_add_picture(
    doc: Document,
    url: str,
    alt: str,
    *,
    resolve_image: ImagePathResolver | None,
) -> bool:
    if resolve_image is None:
        return False
    path = resolve_image(url)
    if path is None or not path.is_file():
        return False
    try:
        doc.add_picture(str(path), width=Inches(5.5))
    except Exception:  # noqa: BLE001 — 坏图不阻断导出
        logger.warning("docx embed image failed path=%s", path, exc_info=True)
        return False
    if alt.strip():
        cap = doc.add_paragraph()
        run = cap.add_run(alt.strip())
        run.italic = True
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
    table = doc.add_table(rows=len(rows), cols=cols)
    table.style = "Table Grid"
    for r_idx, row in enumerate(rows):
        for c_idx in range(cols):
            text = row[c_idx] if c_idx < len(row) else ""
            cell = table.rows[r_idx].cells[c_idx]
            cell.text = ""
            para = cell.paragraphs[0]
            _add_inline_runs(para, text, font_cn=options.font_cn)
            if options.emphasize_tables and r_idx == 0:
                _shade_cell(cell, "D9E2F3")
                for run in para.runs:
                    run.bold = True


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
) -> None:
    if _is_table_block(block):
        _add_markdown_table(doc, block, options=options)
        return

    lines = block.split("\n")
    i = 0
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
            doc.add_heading(title, level=level)
            i += 1
            continue

        image = _IMAGE_LINE_RE.match(stripped)
        if image:
            alt = image.group(1)
            url = image.group(2).strip()
            if not _try_add_picture(doc, url, alt, resolve_image=resolve_image):
                label = alt.strip() or url
                _add_paragraph_with_inline(
                    doc, f"[图片：{label}]", font_cn=options.font_cn
                )
            i += 1
            continue

        ul = _UL_RE.match(stripped)
        if ul:
            _add_paragraph_with_inline(
                doc, ul.group(1).strip(), style="List Bullet", font_cn=options.font_cn
            )
            i += 1
            continue

        ol = _OL_RE.match(stripped)
        if ol:
            _add_paragraph_with_inline(
                doc, ol.group(1).strip(), style="List Number", font_cn=options.font_cn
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

        para = doc.add_paragraph()
        pf = para.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        pf.line_spacing = options.line_height
        pf.first_line_indent = Pt(options.body_font_size_pt * 2)
        for idx, pline in enumerate(para_lines):
            if idx > 0:
                para.add_run().add_break(WD_BREAK.LINE)
            _add_inline_runs(para, pline, font_cn=options.font_cn)


def _add_body_paragraphs(
    doc: Document,
    content_md: str,
    *,
    resolve_image: ImagePathResolver | None = None,
    options: DocxExportOptions,
) -> None:
    text = content_md.strip()
    if not text:
        return
    for block in text.split("\n\n"):
        paragraph = block.strip()
        if paragraph:
            _add_body_block(
                doc, paragraph, resolve_image=resolve_image, options=options
            )


def _sanitize_blind_text(text: str) -> str:
    # 与预检 scan_blind_risks 对齐：企业称谓 + 常见身份关键词一并隐去
    out = _BLIND_ORG_RE.sub("【已隐去】", text)
    return _BLIND_HINT_RE.sub("【已隐去】", out)


def _apply_document_styles(doc: Document, options: DocxExportOptions) -> None:
    font = options.font_cn
    body_pt = options.body_font_size_pt
    _set_style_eastasia_font(doc.styles["Normal"], font, body_pt)
    heading_sizes = {
        "Heading 1": max(body_pt + 4, 16),
        "Heading 2": max(body_pt + 2, 14),
        "Heading 3": max(body_pt + 1, 12),
    }
    for name, size in heading_sizes.items():
        if name in doc.styles:
            _set_style_eastasia_font(doc.styles[name], font, size)

    if options.blind_mode:
        # 暗标：统一字号，去掉彩色倾向
        for style_name in ("Normal", "Heading 1", "Heading 2", "Heading 3"):
            if style_name in doc.styles:
                style = doc.styles[style_name]
                _set_style_eastasia_font(style, "宋体", 12 if style_name != "Heading 1" else 14)
                style.font.color.rgb = RGBColor(0, 0, 0)

    section = doc.sections[0]
    margin = Mm(options.margin_mm)
    section.top_margin = margin
    section.bottom_margin = margin
    section.left_margin = margin
    section.right_margin = margin

    # 暗标强制清空页眉；明标可写简短页眉文案
    header = section.header
    header.is_linked_to_previous = False
    header_para = header.paragraphs[0]
    header_para.text = ""
    if options.header_text and not options.blind_mode:
        run = header_para.add_run(options.header_text.strip())
        _set_run_eastasia_font(run, font)
        run.font.size = Pt(9)

    footer = section.footer
    footer.is_linked_to_previous = False
    footer_para = footer.paragraphs[0]
    footer_para.text = ""
    footer_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if options.page_numbers:
        _add_page_number_field(footer_para)
        for run in footer_para.runs:
            _set_run_eastasia_font(run, font)
            run.font.size = Pt(9)


def _add_static_toc(doc: Document, sections: list[tuple[Any, ...]], *, options: DocxExportOptions) -> None:
    doc.add_heading("目录", level=1)
    for entry in sections:
        level, title, _content, _node_id = _unpack_section(entry)
        title_text = title.strip() or "未命名"
        if options.blind_mode:
            title_text = _sanitize_blind_text(title_text)
        indent = "　" * max(level - 1, 0)
        para = doc.add_paragraph()
        run = para.add_run(f"{indent}{title_text}")
        _set_run_eastasia_font(run, options.font_cn)
        run.font.size = Pt(options.body_font_size_pt)
        # 静态页码占位；正式页码在 Word 打开后由正文书签/页脚体现
        dots = para.add_run(" …… ")
        _set_run_eastasia_font(dots, options.font_cn)
        page = para.add_run("—")
        _set_run_eastasia_font(page, options.font_cn)


def _add_score_index_table(doc: Document, rows: list[dict[str, Any]], *, blind_mode: bool) -> None:
    doc.add_heading("评分响应索引表", level=1)
    table = doc.add_table(rows=1 + len(rows), cols=4)
    table.style = "Table Grid"
    headers = ("评分项", "分值", "响应章节", "页码")
    for col, label in enumerate(headers):
        table.rows[0].cells[col].text = label

    for row_idx, row in enumerate(rows, start=1):
        name = str(row.get("name") or "")
        points = str(row.get("points") or "")
        chapters = str(row.get("chapters") or "")
        bookmark = row.get("bookmark")
        if blind_mode:
            name = _sanitize_blind_text(name)
            chapters = _sanitize_blind_text(chapters)

        cells = table.rows[row_idx].cells
        cells[0].text = name
        cells[1].text = points
        cells[2].text = chapters
        page_cell = cells[3]
        page_cell.text = ""
        para = page_cell.paragraphs[0]
        if bookmark:
            _add_pageref_field(para, str(bookmark))
        else:
            para.add_run("—")


def _unpack_section(entry: tuple[Any, ...]) -> tuple[int, str, str | None, str | None]:
    if len(entry) >= 4:
        level, title, content_md, node_id = entry[0], entry[1], entry[2], entry[3]
        return int(level), str(title), content_md, (str(node_id) if node_id else None)
    level, title, content_md = entry[0], entry[1], entry[2]
    return int(level), str(title), content_md, None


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
        # 兼容旧调用：仅传 blind_mode
        opts = DocxExportOptions(
            font_cn="宋体",
            body_font_size_pt=12,
            line_height=opts.line_height,
            margin_mm=opts.margin_mm,
            page_numbers=opts.page_numbers,
            include_static_toc=opts.include_static_toc,
            header_text=None,
            blind_mode=True,
            emphasize_tables=opts.emphasize_tables,
        )

    _reset_bookmark_ids()
    doc = Document()
    _apply_document_styles(doc, opts)

    if opts.blind_mode:
        doc.add_heading("投标文件", level=0)
    else:
        doc.add_heading(project_title.strip() or "投标文件", level=0)

    if opts.include_static_toc:
        _add_static_toc(doc, list(sections), options=opts)

    if score_index_rows:
        _add_score_index_table(doc, score_index_rows, blind_mode=opts.blind_mode)

    for entry in sections:
        level, title, content_md, node_id = _unpack_section(entry)
        heading_level = min(max(level, 1), 9)
        heading_text = title.strip() or "未命名"
        if opts.blind_mode:
            heading_text = _sanitize_blind_text(heading_text)
        heading_para = doc.add_heading(heading_text, level=heading_level)
        if node_id:
            _add_bookmark_to_paragraph(heading_para, _outline_bookmark_name(node_id))
        if content_md:
            body = _sanitize_blind_text(content_md) if opts.blind_mode else content_md
            _add_body_paragraphs(
                doc, body, resolve_image=resolve_image, options=opts
            )
    return doc


def save_docx(doc: Document, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
