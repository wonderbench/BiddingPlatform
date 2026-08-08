"""将项目标题、目录顺序与章节 Markdown 组装为 DOCX。"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^[-*]\s+(.*)$")
_OL_RE = re.compile(r"^\d+\.\s+(.*)$")
_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
# 整行 Markdown 图片：![alt](url)
_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$")
# 暗标：弱化正文中常见企业称谓片段
_BLIND_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司)"
)

ImagePathResolver = Callable[[str], Path | None]

_next_bookmark_id = 0


def _outline_bookmark_name(node_id: str) -> str:
    """与 export.score_index.outline_bookmark_name 同规则，避免 integrations→domain 依赖。"""
    safe = "".join(ch for ch in str(node_id) if ch.isalnum() or ch == "_")
    return f"outline_{safe}"[:40]


def _alloc_bookmark_id() -> int:
    global _next_bookmark_id  # noqa: PLW0603
    _next_bookmark_id += 1
    return _next_bookmark_id


def _reset_bookmark_ids() -> None:
    global _next_bookmark_id  # noqa: PLW0603
    _next_bookmark_id = 0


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


def _add_pageref_field(paragraph, bookmark_name: str) -> None:
    """Word 打开或打印时由 PAGEREF 解析页码。"""
    run_begin = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run_begin._r.append(fld_begin)

    run_instr = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" PAGEREF {bookmark_name} \\h "
    run_instr._r.append(instr)

    run_sep = paragraph.add_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run_sep._r.append(fld_sep)

    run_result = paragraph.add_run("—")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run_result._r.append(fld_end)


def _add_inline_runs(paragraph, text: str) -> None:
    pos = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > pos:
            paragraph.add_run(text[pos : match.start()])
        token = match.group(0)
        if token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
        elif token.startswith("*") and token.endswith("*"):
            run = paragraph.add_run(token[1:-1])
            run.italic = True
        pos = match.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


def _add_paragraph_with_inline(doc: Document, text: str, style: str | None = None) -> None:
    para = doc.add_paragraph(style=style)
    _add_inline_runs(para, text)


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


def _is_block_boundary(stripped: str) -> bool:
    return bool(
        not stripped
        or _HEADING_RE.match(stripped)
        or _UL_RE.match(stripped)
        or _OL_RE.match(stripped)
        or _IMAGE_LINE_RE.match(stripped)
    )


def _add_body_block(
    doc: Document,
    block: str,
    *,
    resolve_image: ImagePathResolver | None = None,
) -> None:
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
                _add_paragraph_with_inline(doc, f"[图片：{label}]")
            i += 1
            continue

        ul = _UL_RE.match(stripped)
        if ul:
            _add_paragraph_with_inline(doc, ul.group(1).strip(), style="List Bullet")
            i += 1
            continue

        ol = _OL_RE.match(stripped)
        if ol:
            _add_paragraph_with_inline(doc, ol.group(1).strip(), style="List Number")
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
        for idx, pline in enumerate(para_lines):
            if idx > 0:
                para.add_run().add_break(WD_BREAK.LINE)
            _add_inline_runs(para, pline)


def _add_body_paragraphs(
    doc: Document,
    content_md: str,
    *,
    resolve_image: ImagePathResolver | None = None,
) -> None:
    text = content_md.strip()
    if not text:
        return
    for block in text.split("\n\n"):
        paragraph = block.strip()
        if paragraph:
            _add_body_block(doc, paragraph, resolve_image=resolve_image)


def _sanitize_blind_text(text: str) -> str:
    return _BLIND_ORG_RE.sub("【已隐去】", text)


def _apply_blind_styles(doc: Document) -> None:
    """暗标：正文与标题统一宋体、固定字号，避免封面式主标题。"""
    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal.font.size = Pt(12)
    for style_name in ("Heading 1", "Heading 2", "Heading 3"):
        if style_name in doc.styles:
            style = doc.styles[style_name]
            style.font.name = "宋体"
            style.font.size = Pt(14 if style_name == "Heading 1" else 12)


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
) -> Document:
    """sections: (outline_level, title, optional content_md[, optional outline_node_id])."""
    _reset_bookmark_ids()
    doc = Document()
    if blind_mode:
        _apply_blind_styles(doc)
        # 暗标不输出可识别项目/单位主标题
        doc.add_heading("投标文件", level=0)
    else:
        doc.add_heading(project_title.strip() or "投标文件", level=0)

    if score_index_rows:
        _add_score_index_table(doc, score_index_rows, blind_mode=blind_mode)

    for entry in sections:
        level, title, content_md, node_id = _unpack_section(entry)
        heading_level = min(max(level, 1), 9)
        heading_text = title.strip() or "未命名"
        if blind_mode:
            heading_text = _sanitize_blind_text(heading_text)
        heading_para = doc.add_heading(heading_text, level=heading_level)
        if node_id:
            _add_bookmark_to_paragraph(heading_para, _outline_bookmark_name(node_id))
        if content_md:
            body = _sanitize_blind_text(content_md) if blind_mode else content_md
            _add_body_paragraphs(doc, body, resolve_image=resolve_image)
    return doc


def save_docx(doc: Document, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
