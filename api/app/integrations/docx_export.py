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


_ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
}

_TOC_LEADER = {
    "dots": " …… ",
    "none": " ",
    "dash": " ---- ",
}


@dataclass(frozen=True)
class DocxExportOptions:
    """integrations 侧排版参数（与域 DTO 解耦，避免反向依赖）。"""

    font_cn: str = "宋体"
    body_font_size_pt: float = 12
    line_height: float = 1.5
    # 旧单边距字段保留；实际写入以四边为准
    margin_mm: float = 25
    margin_top_mm: float = 25
    margin_bottom_mm: float = 25
    margin_left_mm: float = 25
    margin_right_mm: float = 25
    page_numbers: bool = True
    page_number_align: str = "center"
    page_number_format: str = "numeric"
    include_static_toc: bool = True
    toc_max_level: int = 3
    toc_leader: str = "dots"
    header_text: str | None = None
    blind_mode: bool = False
    # (font_cn, size_pt, align) — h1/h2/h3
    heading_h1: tuple[str, float, str] = ("宋体", 16.0, "center")
    heading_h2: tuple[str, float, str] = ("宋体", 14.0, "left")
    heading_h3: tuple[str, float, str] = ("宋体", 12.0, "left")
    table_outer_border_pt: float = 0.5
    table_inner_border_pt: float = 0.5
    table_header_fill: str | None = None
    table_odd_row_fill: str | None = None
    table_even_row_fill: str | None = None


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


def _border_el(edge: str, pt: float) -> OxmlElement:
    el = OxmlElement(f"w:{edge}")
    el.set(qn("w:val"), "single")
    # OOXML sz 单位为 1/8 pt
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
    outer = options.table_outer_border_pt
    inner = options.table_inner_border_pt
    for r_idx, row in enumerate(rows):
        for c_idx in range(cols):
            text = row[c_idx] if c_idx < len(row) else ""
            cell = table.rows[r_idx].cells[c_idx]
            cell.text = ""
            para = cell.paragraphs[0]
            _add_inline_runs(para, text, font_cn=options.font_cn)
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
            if r_idx == 0 and options.table_header_fill:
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


def _normalize_heading_compare(text: str) -> str:
    """标题比对：去空白与常见序号前缀。"""
    s = re.sub(r"\s+", "", (text or "").strip())
    s = re.sub(r"^[0-9]+(\.[0-9]+)*[\.、．]?", "", s)
    s = re.sub(r"^[（(]?[一二三四五六七八九十百千]+[)）]?[、．.]?", "", s)
    s = re.sub(r"^第[一二三四五六七八九十百千0-9]+[章节条款项][、．.]?", "", s)
    return s


def _strip_leading_duplicate_heading(content_md: str, section_title: str) -> str:
    """若正文首个 ATX 标题与目录节点标题同文，则剥掉，避免 DOCX 双标题。"""
    text = (content_md or "").lstrip()
    if not text or not (section_title or "").strip():
        return content_md or ""
    match = _HEADING_RE.match(text.split("\n", 1)[0].strip())
    if not match:
        return content_md or ""
    body_title = match.group(2).strip()
    if _normalize_heading_compare(body_title) != _normalize_heading_compare(section_title):
        return content_md or ""
    rest = text.split("\n", 1)[1] if "\n" in text else ""
    return rest.lstrip("\n")


def _sanitize_blind_text(text: str) -> str:
    # 与预检 scan_blind_risks 对齐：企业称谓 + 常见身份关键词一并隐去
    out = _BLIND_ORG_RE.sub("【已隐去】", text)
    return _BLIND_HINT_RE.sub("【已隐去】", out)


def _apply_heading_level_style(style, font_cn: str, size_pt: float, align: str) -> None:
    _set_style_eastasia_font(style, font_cn, size_pt)
    style.paragraph_format.alignment = _ALIGN_MAP.get(align, WD_ALIGN_PARAGRAPH.LEFT)


def _apply_document_styles(doc: Document, options: DocxExportOptions) -> None:
    font = options.font_cn
    body_pt = options.body_font_size_pt
    _set_style_eastasia_font(doc.styles["Normal"], font, body_pt)

    for style_name, heading in (
        ("Heading 1", options.heading_h1),
        ("Heading 2", options.heading_h2),
        ("Heading 3", options.heading_h3),
    ):
        if style_name in doc.styles:
            _apply_heading_level_style(doc.styles[style_name], heading[0], heading[1], heading[2])

    if options.blind_mode:
        for style_name in ("Normal", "Heading 1", "Heading 2", "Heading 3"):
            if style_name in doc.styles:
                doc.styles[style_name].font.color.rgb = RGBColor(0, 0, 0)

    section = doc.sections[0]
    section.top_margin = Mm(options.margin_top_mm)
    section.bottom_margin = Mm(options.margin_bottom_mm)
    section.left_margin = Mm(options.margin_left_mm)
    section.right_margin = Mm(options.margin_right_mm)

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
    footer_para.alignment = _ALIGN_MAP.get(
        options.page_number_align, WD_ALIGN_PARAGRAPH.CENTER
    )
    if options.page_numbers:
        if options.page_number_format == "cn_page":
            prefix = footer_para.add_run("第")
            _set_run_eastasia_font(prefix, font)
            prefix.font.size = Pt(9)
            _add_page_number_field(footer_para)
            suffix = footer_para.add_run("页")
            _set_run_eastasia_font(suffix, font)
            suffix.font.size = Pt(9)
        else:
            _add_page_number_field(footer_para)
        for run in footer_para.runs:
            _set_run_eastasia_font(run, font)
            run.font.size = Pt(9)


def _add_static_toc(doc: Document, sections: list[tuple[Any, ...]], *, options: DocxExportOptions) -> None:
    doc.add_heading("目录", level=1)
    leader = _TOC_LEADER.get(options.toc_leader, _TOC_LEADER["dots"])
    for entry in sections:
        level, title, _content, _node_id = _unpack_section(entry)
        if level > options.toc_max_level:
            continue
        title_text = title.strip() or "未命名"
        if options.blind_mode:
            title_text = _sanitize_blind_text(title_text)
        indent = "　" * max(level - 1, 0)
        para = doc.add_paragraph()
        run = para.add_run(f"{indent}{title_text}")
        _set_run_eastasia_font(run, options.font_cn)
        run.font.size = Pt(options.body_font_size_pt)
        # 静态页码占位；正式页码在 Word 打开后由正文书签/页脚体现
        dots = para.add_run(leader)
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
        # 兼容旧调用：仅传 blind_mode；保留其余字段，强制清表填色与页眉
        opts = DocxExportOptions(
            font_cn=opts.font_cn,
            body_font_size_pt=opts.body_font_size_pt,
            line_height=opts.line_height,
            margin_mm=opts.margin_mm,
            margin_top_mm=opts.margin_top_mm,
            margin_bottom_mm=opts.margin_bottom_mm,
            margin_left_mm=opts.margin_left_mm,
            margin_right_mm=opts.margin_right_mm,
            page_numbers=opts.page_numbers,
            page_number_align=opts.page_number_align,
            page_number_format=opts.page_number_format,
            include_static_toc=opts.include_static_toc,
            toc_max_level=opts.toc_max_level,
            toc_leader=opts.toc_leader,
            header_text=None,
            blind_mode=True,
            heading_h1=opts.heading_h1,
            heading_h2=opts.heading_h2,
            heading_h3=opts.heading_h3,
            table_outer_border_pt=opts.table_outer_border_pt,
            table_inner_border_pt=opts.table_inner_border_pt,
            table_header_fill=None,
            table_odd_row_fill=None,
            table_even_row_fill=None,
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
            # 目录节点已写 Word 标题；剥正文开篇同名 ATX，避免连续重复
            deduped = _strip_leading_duplicate_heading(content_md, heading_text)
            body = _sanitize_blind_text(deduped) if opts.blind_mode else deduped
            _add_body_paragraphs(
                doc, body, resolve_image=resolve_image, options=opts
            )
    return doc


def save_docx(doc: Document, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
