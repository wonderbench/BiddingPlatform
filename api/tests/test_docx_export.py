"""DOCX 导出 Markdown 正文渲染。"""

from __future__ import annotations

import struct
import zlib
import zipfile
from io import BytesIO
from pathlib import Path

from app.integrations.docx_export import build_project_docx


def _write_tiny_png(path: Path) -> None:
    """写一张 1×1 PNG，避免测试依赖 Pillow。"""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"\x00" + b"\x00\x00\x00"  # filter + RGB pixel
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)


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


def test_docx_embeds_markdown_image(tmp_path: Path) -> None:
    img_path = tmp_path / "lab.png"
    _write_tiny_png(img_path)

    resolved: list[str] = []

    def resolve(url: str) -> Path | None:
        resolved.append(url)
        if "img-1" in url:
            return img_path
        return None

    body = "前言段落。\n\n![试验设备](/api/v1/images/images/img-1/file)\n\n后文。"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body, "n1")],
        resolve_image=resolve,
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        names = zf.namelist()
        xml = zf.read("word/document.xml").decode("utf-8")

    assert any(n.startswith("word/media/") for n in names)
    assert "试验设备" in xml
    assert resolved == ["/api/v1/images/images/img-1/file"]


def test_docx_missing_image_falls_back_to_placeholder() -> None:
    body = "![缺失图](/api/v1/images/images/missing/file)"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body)],
        resolve_image=lambda _url: None,
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        names = zf.namelist()
        xml = zf.read("word/document.xml").decode("utf-8")
    assert not any(n.startswith("word/media/") for n in names)
    assert "图片：缺失图" in xml
