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
    assert 'w:name="outline_node1"' in xml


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


def test_docx_bookmark_sanitizes_uuid_hyphens() -> None:
    node_id = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
    expected = "outline_a1b2c3d4e5f67890abcdef1234567890"
    assert len(expected) == 40
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文", node_id)],
        score_index_rows=[
            {
                "name": "质量",
                "points": "6",
                "chapters": "第一章",
                "bookmark": expected,
            },
        ],
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert expected in xml
    assert f"outline_{node_id}" not in xml
    assert len(expected) <= 40