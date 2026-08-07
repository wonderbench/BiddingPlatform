"""将项目标题、目录顺序与章节 Markdown 组装为 DOCX。"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_BREAK

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^[-*]\s+(.*)$")
_OL_RE = re.compile(r"^\d+\.\s+(.*)$")
_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")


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


def _add_body_block(doc: Document, block: str) -> None:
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
            if not nxt or _HEADING_RE.match(nxt) or _UL_RE.match(nxt) or _OL_RE.match(nxt):
                break
            para_lines.append(nxt)
            i += 1

        para = doc.add_paragraph()
        for idx, pline in enumerate(para_lines):
            if idx > 0:
                para.add_run().add_break(WD_BREAK.LINE)
            _add_inline_runs(para, pline)


def _add_body_paragraphs(doc: Document, content_md: str) -> None:
    text = content_md.strip()
    if not text:
        return
    for block in text.split("\n\n"):
        paragraph = block.strip()
        if paragraph:
            _add_body_block(doc, paragraph)


def build_project_docx(
    project_title: str,
    sections: list[tuple[int, str, str | None]],
) -> Document:
    """sections: (outline_level, title, optional chapter content_md)."""
    doc = Document()
    doc.add_heading(project_title.strip() or "投标文件", level=0)
    for level, title, content_md in sections:
        heading_level = min(max(level, 1), 9)
        doc.add_heading(title.strip() or "未命名", level=heading_level)
        if content_md:
            _add_body_paragraphs(doc, content_md)
    return doc


def save_docx(doc: Document, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
