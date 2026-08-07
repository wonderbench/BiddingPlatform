"""DOCX 导出 Markdown 正文渲染。"""

from __future__ import annotations

import zipfile
from io import BytesIO

from app.integrations.docx_export import build_project_docx


def test_docx_renders_markdown_headings_and_bold() -> None:
    doc = build_project_docx(
        "测试项目",
        [
            (
                1,
                "第一章",
                "## 小节标题\n\n这是 **加粗** 词语。\n\n- 列表项一\n- 列表项二",
            ),
        ],
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")

    assert "**" not in xml
    assert "加粗" in xml
    assert "小节标题" in xml
