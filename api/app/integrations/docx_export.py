"""将项目标题、目录顺序与章节 Markdown 组装为 DOCX。"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Pt

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^[-*]\s+(.*)$")
_OL_RE = re.compile(r"^\d+\.\s+(.*)$")
_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
# 暗标：弱化正文中常见企业称谓片段
_BLIND_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司)"
)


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


def build_project_docx(
    project_title: str,
    sections: list[tuple[int, str, str | None]],
    *,
    blind_mode: bool = False,
) -> Document:
    """sections: (outline_level, title, optional chapter content_md)."""
    doc = Document()
    if blind_mode:
        _apply_blind_styles(doc)
        # 暗标不输出可识别项目/单位主标题
        doc.add_heading("投标文件", level=0)
    else:
        doc.add_heading(project_title.strip() or "投标文件", level=0)
    for level, title, content_md in sections:
        heading_level = min(max(level, 1), 9)
        heading_text = title.strip() or "未命名"
        if blind_mode:
            heading_text = _sanitize_blind_text(heading_text)
        doc.add_heading(heading_text, level=heading_level)
        if content_md:
            body = _sanitize_blind_text(content_md) if blind_mode else content_md
            _add_body_paragraphs(doc, body)
    return doc


def save_docx(doc: Document, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
