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
                "node-1",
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
    assert "bookmarkStart" in xml
    assert 'w:name="outline_node-1"' in xml


def test_docx_includes_score_index_table() -> None:
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文", "n1")],
        score_index_rows=[
            {
                "name": "技术方案",
                "points": "30",
                "chapters": "第一章",
                "bookmark": "outline_n1",
            },
        ],
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")

    assert "评分响应索引表" in xml
    assert "技术方案" in xml
    assert "PAGEREF" in xml
    assert "outline_n1" in xml
