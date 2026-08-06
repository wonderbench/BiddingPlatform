"""将项目标题、目录顺序与章节 Markdown 组装为 DOCX。"""

from __future__ import annotations

from pathlib import Path

from docx import Document


def _add_body_paragraphs(doc: Document, content_md: str) -> None:
    text = content_md.strip()
    if not text:
        return
    for block in text.split("\n\n"):
        paragraph = block.strip()
        if paragraph:
            doc.add_paragraph(paragraph)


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
