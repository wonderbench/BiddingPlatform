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


def test_docx_visible_outline_excludes_split_volume_title_and_has_no_toc_field() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (0, "第一册 施工组织", "册正文", "l1"),
            (1, "总体部署", "部署正文", "l2"),
            (2, "资源配置", "配置正文", "l3"),
        ],
        options=DocxExportOptions(
            cover_enabled=False,
            toc_mode="visible_outline",
            toc_max_level=2,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert texts[:3] == ["目录", "总体部署", "资源配置"]
    assert texts.count("第一册 施工组织") == 1

    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert " TOC " not in xml


def test_docx_adds_half_line_only_to_first_normal_or_list_after_table() -> None:
    from docx.oxml.ns import qn

    from app.integrations.docx_export import DocxExportOptions

    body = (
        "| A | B |\n| --- | --- |\n| 1 | 2 |\n\n"
        "表后正文。\n\n"
        "后续正文。\n\n"
        "| C | D |\n| --- | --- |\n| 3 | 4 |\n\n"
        "- 表后列表\n\n"
        "| E | F |\n| --- | --- |\n| 5 | 6 |\n\n"
        "## 表后标题"
    )
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body, "n1")],
        options=DocxExportOptions(cover_enabled=False, toc_mode="none"),
    )
    by_text = {p.text.strip(): p for p in doc.paragraphs if p.text.strip()}

    def before_lines(text: str) -> str | None:
        spacing = by_text[text]._p.pPr.find(qn("w:spacing"))
        return spacing.get(qn("w:beforeLines")) if spacing is not None else None

    assert before_lines("表后正文。") == "50"
    assert before_lines("后续正文。") is None
    assert before_lines("• 表后列表") == "50"
    assert before_lines("表后标题") is None


def test_docx_strips_leading_heading_matching_section_title() -> None:
    """目录节点标题已写入 Word 时，剥掉正文开篇同名 ATX，避免双标题。"""
    doc = build_project_docx(
        "测试项目",
        [
            (2, "质量保障", "## 质量保障\n\n落实专人专岗。", "n-quality"),
            (2, "进度计划", "## 其他小节\n\n正文保留内嵌标题。", "n-plan"),
        ],
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert texts.count("质量保障") == 1
    assert "落实专人专岗。" in texts
    assert "其他小节" in texts
    assert "正文保留内嵌标题。" in texts


def test_docx_body_markdown_headings_do_not_use_outline_styles() -> None:
    """正文内 ATX 不得写入 Heading1–3，避免 TOC 域膨胀。"""
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (
                1,
                "第一章",
                "## 文内二级\n\n正文。\n\n### 文内三级\n\n更多。",
                "n1",
            ),
            (2, "第二节", "仅节标题", "n2"),
        ],
        options=DocxExportOptions(include_static_toc=False, cover_enabled=False),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    # 大纲树：第一章 Heading1、第二节 Heading2；文内标题无 Heading*
    assert xml.count('w:val="Heading1"') == 1
    assert xml.count('w:val="Heading2"') == 1
    assert 'w:val="Heading3"' not in xml
    assert "文内二级" in xml
    assert "文内三级" in xml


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
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.image.image import Image
    from docx.oxml.ns import qn
    from docx.shared import Twips

    from app.integrations.docx_export import DocxExportOptions, _usable_width_twips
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

    picture = next(p for p in doc.paragraphs if p._p.xpath(".//w:drawing"))
    extent = picture._p.xpath(".//wp:inline/wp:extent")[0]
    caption = next(p for p in doc.paragraphs if p.text.strip() == "试验设备")
    assert picture.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert picture.paragraph_format.keep_with_next is True
    assert int(extent.get("cx")) == Image.from_file(str(img_path)).width
    assert int(extent.get("cx")) < int(Twips(_usable_width_twips(DocxExportOptions())))
    assert caption.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert caption.paragraph_format.first_line_indent == 0
    assert all(not run.italic for run in caption.runs)
    assert all(float(run.font.size.pt) == 10.5 for run in caption.runs if run.text.strip())
    fonts = caption.runs[0]._element.rPr.rFonts
    assert fonts.get(qn("w:eastAsia")) == "宋体"
    assert fonts.get(qn("w:ascii")) == "Times New Roman"
    assert 'w:sz w:val="21"' in xml


def test_docx_caps_large_markdown_image_at_usable_width() -> None:
    from docx.image.image import Image
    from docx.shared import Twips

    from app.integrations.docx_export import DocxExportOptions, _usable_width_twips

    image_path = Path(__file__).resolve().parents[2] / "asset" / "logopure.png"
    options = DocxExportOptions()
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "![项目图](/images/large/file)", "n1")],
        options=options,
        resolve_image=lambda _url: image_path,
    )

    picture = next(p for p in doc.paragraphs if p._p.xpath(".//w:drawing"))
    extent = picture._p.xpath(".//wp:inline/wp:extent")[0]
    max_width = int(Twips(_usable_width_twips(options)))
    assert Image.from_file(str(image_path)).width > max_width
    assert int(extent.get("cx")) == max_width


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


def test_docx_front_matter_titles_are_not_heading1() -> None:
    """「目录」「评分响应索引表」不用 Heading 1，避免 TOC 域收录自身。"""
    from app.integrations.docx_export import DocxExportOptions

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
        options=DocxExportOptions(
            cover_enabled=False,
            include_static_toc=True,
            chapter_section_break=False,
        ),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")

    assert "目录" in xml
    assert "评分响应索引表" in xml
    # 正文一级章仍用 Heading1；前置换页标题不应带该样式
    assert xml.count('w:val="Heading1"') == 1


def test_docx_static_toc_and_markdown_table() -> None:
    from app.integrations.docx_export import DocxExportOptions

    body = "| 列A | 列B |\n| --- | --- |\n| 1 | **加粗** |"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body, "n1"), (2, "第二节", "正文", "n2")],
        options=DocxExportOptions(
            include_static_toc=True,
            page_numbers=True,
            font_cn="黑体",
            cover_enabled=False,
            margin_top_mm=20,
            margin_bottom_mm=20,
            margin_left_mm=20,
            margin_right_mm=20,
            table_header_fill="D9E2F3",
        ),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        footer_files = [n for n in zf.namelist() if n.startswith("word/footer")]
        assert footer_files
        footer_xml = zf.read(footer_files[0]).decode("utf-8")

    assert "目录" in xml
    assert "TOC" in xml
    assert "列A" in xml
    assert "加粗" in xml
    assert "tbl" in xml
    assert "PAGE" in footer_xml
    assert 'w:fill="D9E2F3"' in xml


def test_docx_toc_max_level_in_field_instruction() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (1, "一级可见", "正文", "n1"),
            (2, "二级可见", "正文", "n2"),
            (3, "三级应隐藏", "正文", "n3"),
        ],
        options=DocxExportOptions(
            include_static_toc=True,
            toc_max_level=2,
            cover_enabled=False,
        ),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")

    assert 'TOC \\o "1-2"' in xml or "TOC \\o &quot;1-2&quot;" in xml or 'TOC \\o "1-2"' in xml
    # 域未更新前正文标题仍在；静态「—」占位目录已移除
    assert "一级可见" in xml
    assert xml.count("—") == 0 or "（请在 Word" in xml


def test_docx_a4_page_size_and_header_distance() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文")],
        options=DocxExportOptions(
            paper_size="a4",
            include_static_toc=False,
            page_numbers=False,
            cover_enabled=False,
            header_distance_mm=20,
            footer_distance_mm=20,
        ),
    )
    section = doc.sections[0]
    assert abs(float(section.page_width.mm) - 210) < 0.5
    assert abs(float(section.page_height.mm) - 297) < 0.5
    assert abs(float(section.header_distance.mm) - 20) < 0.05
    assert abs(float(section.footer_distance.mm) - 20) < 0.05


def test_docx_ordered_list_keeps_source_numbers() -> None:
    from app.integrations.docx_export import DocxExportOptions

    body = "1. 首段甲\n2. 首段乙\n\n其他。\n\n1. 次段丙\n2. 次段丁"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body)],
        options=DocxExportOptions(include_static_toc=False, cover_enabled=False),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "1. 首段甲" in texts
    assert "1. 次段丙" in texts
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "ListNumber" not in xml


def test_docx_cover_disabled_skips_title() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "项目名称不应作为封面",
        [(1, "第一章", "正文")],
        options=DocxExportOptions(
            cover_enabled=False,
            include_static_toc=False,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "项目名称不应作为封面" not in texts
    assert "第一章" in texts


def test_docx_chapter_section_break_adds_sections() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (1, "第一章", "甲", "n1"),
            (2, "1.1 小节", "乙", "n2"),
            (1, "第二章", "丙", "n3"),
        ],
        options=DocxExportOptions(
            cover_enabled=False,
            include_static_toc=True,
            chapter_section_break=True,
        ),
    )
    # 前置换页节 + 至少两个章节
    assert len(doc.sections) >= 3


def test_docx_four_margins_in_sect_pr() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文")],
        options=DocxExportOptions(
            include_static_toc=False,
            page_numbers=False,
            margin_top_mm=18,
            margin_bottom_mm=22,
            margin_left_mm=28,
            margin_right_mm=30,
        ),
    )
    section = doc.sections[0]
    assert abs(float(section.top_margin.mm) - 18) < 0.05
    assert abs(float(section.bottom_margin.mm) - 22) < 0.05
    assert abs(float(section.left_margin.mm) - 28) < 0.05
    assert abs(float(section.right_margin.mm) - 30) < 0.05

    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "w:pgMar" in xml
    assert 'w:top="' in xml
    assert 'w:bottom="' in xml
    assert 'w:left="' in xml
    assert 'w:right="' in xml


def test_docx_blind_strips_org_and_skips_header() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "某某有限公司项目",
        [(1, "某某有限公司方案", "正文由某某有限公司提供", "n1")],
        options=DocxExportOptions(
            blind_mode=True,
            cover_enabled=True,
            header_text="应被清除的页眉",
            include_static_toc=False,
        ),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        header_files = [n for n in zf.namelist() if n.startswith("word/header")]
        header_xml = zf.read(header_files[0]).decode("utf-8") if header_files else ""

    assert "投标文件" in xml
    assert "【已隐去】" in xml
    assert "某某有限公司" not in xml
    assert "应被清除的页眉" not in header_xml


def test_docx_toc_leader_applied_to_toc_styles() -> None:
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文", "n1")],
        options=DocxExportOptions(
            include_static_toc=True,
            toc_leader="dash",
            toc_max_level=2,
            cover_enabled=False,
        ),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        styles = zf.read("word/styles.xml").decode("utf-8")
    assert 'w:leader="hyphen"' in styles


def test_docx_markdown_table_writes_tbl_grid() -> None:
    from app.integrations.docx_export import DocxExportOptions

    body = "| 列A | 列B |\n| --- | --- |\n| 1 | 2 |"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body, "n1")],
        options=DocxExportOptions(include_static_toc=False, cover_enabled=False),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "w:tblGrid" in xml
    assert 'w:type="fixed"' in xml or "w:tblLayout" in xml


def test_docx_table_caption_centered_no_indent() -> None:
    """表题居中、无首行缩进；正文提及「表1」不误判。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING

    from app.integrations.docx_export import DocxExportOptions

    body = (
        "正文说明见表1相关要求。\n\n"
        "**表1 道路检测范围一览**\n\n"
        "| 列A | 列B |\n| --- | --- |\n| 甲 | 乙 |"
    )
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body, "n1")],
        options=DocxExportOptions(include_static_toc=False, cover_enabled=False),
    )
    caption = next(p for p in doc.paragraphs if "表1 道路检测范围一览" in p.text)
    assert caption.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert caption.paragraph_format.first_line_indent == 0 or (
        caption.paragraph_format.first_line_indent is not None
        and float(caption.paragraph_format.first_line_indent.pt) == 0
    )
    assert all(run.bold for run in caption.runs if run.text.strip())

    narrative = next(p for p in doc.paragraphs if "正文说明见表1" in p.text)
    assert narrative.alignment != WD_ALIGN_PARAGRAPH.CENTER
    assert narrative.paragraph_format.line_spacing_rule == WD_LINE_SPACING.MULTIPLE


def test_docx_table_cells_single_spacing_and_header_height() -> None:
    """表格单元格居中单倍无缩进；表头行高至少 1.0cm。"""
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING

    from app.integrations.docx_export import DocxExportOptions

    body = "| 列A | 列B |\n| --- | --- |\n| 甲 | 乙 |"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", body, "n1")],
        options=DocxExportOptions(include_static_toc=False, cover_enabled=False),
    )
    assert len(doc.tables) >= 1
    table = doc.tables[-1]
    header = table.rows[0]
    assert abs(float(header.height.cm) - 1.0) < 0.05
    assert header.height_rule == WD_ROW_HEIGHT_RULE.AT_LEAST

    cell_para = table.rows[1].cells[0].paragraphs[0]
    assert cell_para.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert cell_para.paragraph_format.line_spacing_rule == WD_LINE_SPACING.SINGLE
    indent = cell_para.paragraph_format.first_line_indent
    assert indent is None or float(indent.pt) == 0


def test_docx_heading_styles_use_body_line_height() -> None:
    """Heading1–3 与分册章题行距跟随 options.line_height（如 1.5）。"""
    from docx.enum.text import WD_LINE_SPACING
    from docx.oxml.ns import qn

    from app.domains.export.split import promote_outline_levels
    from app.integrations.docx_export import DocxExportOptions

    sections = promote_outline_levels(
        [
            (1, "第一章", "章正文", "l1"),
            (2, "第一节", "节正文", "l2"),
            (3, "1.1 条目", "条正文", "l3"),
        ]
    )
    doc = build_project_docx(
        "测试项目",
        sections,
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            line_height=1.5,
            heading_h1=("宋体", 16.0, "center"),
            heading_h2=("宋体", 14.0, "left"),
        ),
    )
    # python-docx 会把 1.5 倍行距收成 ONE_POINT_FIVE，Word 里仍是 1.5。
    ok_rules = {WD_LINE_SPACING.MULTIPLE, WD_LINE_SPACING.ONE_POINT_FIVE}
    for name in ("Heading 1", "Heading 2", "Heading 3"):
        st = doc.styles[name]
        assert st.paragraph_format.line_spacing_rule in ok_rules
        assert abs(float(st.paragraph_format.line_spacing) - 1.5) < 0.01
        sp = st.element.find(qn("w:pPr")).find(qn("w:spacing"))
        assert sp.get(qn("w:lineRule")) == "auto"
        assert sp.get(qn("w:line")) == "360"  # 1.5 × 240

    chapter = next(p for p in doc.paragraphs if p.text.strip() == "第一章")
    assert chapter.paragraph_format.line_spacing_rule in ok_rules
    assert abs(float(chapter.paragraph_format.line_spacing) - 1.5) < 0.01


def test_docx_fonts_include_east_asia_language_for_body_heading_and_toc() -> None:
    from docx.oxml.ns import qn
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "中英 Mixed body", "l1")],
        options=DocxExportOptions(include_static_toc=True, toc_mode="word_field", cover_enabled=False),
    )
    for style_name, expected_font in (("Normal", "宋体"), ("Heading 1", "黑体"), ("TOC 1", "宋体")):
        r_pr = doc.styles[style_name].element.get_or_add_rPr()
        assert r_pr.rFonts.get(qn("w:eastAsia")) == expected_font
        assert r_pr.find(qn("w:lang")).get(qn("w:eastAsia")) == "zh-CN"
    body_run = next(run for paragraph in doc.paragraphs for run in paragraph.runs if "Mixed" in run.text)
    assert body_run._element.rPr.find(qn("w:lang")).get(qn("w:eastAsia")) == "zh-CN"


def test_docx_header_background_is_behind_body_not_front_matter() -> None:
    from pathlib import Path
    from app.integrations.docx_export import DocxExportOptions

    background = Path(__file__).resolve().parents[2] / "asset" / "logopure.png"
    doc = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文", "l1")],
        options=DocxExportOptions(
            toc_mode="visible_outline",
            include_static_toc=True,
            cover_enabled=False,
            chapter_section_break=False,
            header_background_path=background,
        ),
    )
    assert len(doc.sections) == 2
    assert "wp:anchor" not in doc.sections[0].header._element.xml
    body_header_xml = doc.sections[1].header._element.xml
    assert "wp:anchor" in body_header_xml
    assert 'behindDoc="1"' in body_header_xml
    assert "wp:wrapNone" in body_header_xml

    blind = build_project_docx(
        "测试项目",
        [(1, "第一章", "正文", "l1")],
        options=DocxExportOptions(header_background_path=background, blind_mode=True),
    )
    assert "wp:anchor" not in blind.sections[0].header._element.xml


def test_docx_promoted_levels_l1_not_heading1() -> None:
    """分册提升后：原 L1→无大纲章题；原 L2→Heading1；原 L3→Heading2。"""
    from app.domains.export.split import promote_outline_levels
    from app.integrations.docx_export import DocxExportOptions

    sections = promote_outline_levels(
        [
            (1, "施工组织设计", "章正文", "l1"),
            (2, "总体部署", "节正文", "l2"),
            (3, "人员配置", "条正文", "l3"),
        ]
    )
    doc = build_project_docx(
        "测试项目",
        sections,
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            heading_h1=("宋体", 16.0, "center"),
        ),
    )
    buf = BytesIO()
    doc.save(buf)
    with zipfile.ZipFile(buf) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert xml.count('w:val="Heading1"') == 1
    assert xml.count('w:val="Heading2"') == 1
    assert "施工组织设计" in xml
    assert "总体部署" in xml
    # 章题居中段落，不应写成 Heading1
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert texts[0] == "施工组织设计"
    assert doc.paragraphs[0].style.name not in ("Heading 1", "Heading1")


def test_docx_body_subtitle_keeps_left_indent_not_caption() -> None:
    """短行整段加粗按正文小标题：左对齐+首行缩进，非表题居中。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (
                1,
                "第一章",
                "**质量目标**\n\n正文段落。\n\n**表 1 材料一览**\n\n| A | B |\n| --- | --- |\n| 1 | 2 |",
                "n1",
            )
        ],
        options=DocxExportOptions(include_static_toc=False, cover_enabled=False),
    )
    subtitle = next(p for p in doc.paragraphs if p.text.strip() == "质量目标")
    assert subtitle.alignment in (None, WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY)
    assert subtitle.paragraph_format.first_line_indent == Pt(24)  # 12pt * 2
    assert all(run.bold for run in subtitle.runs if run.text.strip())

    caption = next(p for p in doc.paragraphs if "表 1 材料一览" in p.text)
    assert caption.alignment == WD_ALIGN_PARAGRAPH.CENTER
    indent = caption.paragraph_format.first_line_indent
    assert indent is None or float(indent.pt) == 0


def test_docx_numbers_promoted_headings_and_body_subtitles() -> None:
    """分册升格后 H1/H2 带第x节/一、；正文小标题在二级目录内编 1、。"""
    from app.domains.export.split import apply_promoted_heading_numbers, promote_outline_levels
    from app.integrations.docx_export import DocxExportOptions

    sections = apply_promoted_heading_numbers(
        promote_outline_levels(
            [
                (1, "一、检测章", None, "l1"),
                (2, "（一）检测程序", None, "l2"),
                (
                    3,
                    "检测范围界定",
                    "**八路边界一表锁定**\n\n说明段。\n\n**独立性控制原则**\n\n再说明。",
                    "l3a",
                ),
                (
                    3,
                    "检测依据梳理",
                    "**先锁定标尺再判定结果**\n\n条目正文。",
                    "l3b",
                ),
            ]
        )
    )
    doc = build_project_docx(
        "测试项目",
        sections,
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            number_body_subtitles=True,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "第一节 检测程序" in texts
    assert "一、 检测范围界定" in texts
    assert "二、 检测依据梳理" in texts
    assert "1、 八路边界一表锁定" in texts
    assert "2、 独立性控制原则" in texts
    # 下一二级目录内小标题重新从 1 起编
    assert "1、 先锁定标尺再判定结果" in texts
    assert "八路边界一表锁定" not in [t for t in texts if not t.startswith("1、")]


def test_docx_custom_keeps_numbered_body_subtitles_and_strips_dup_bold() -> None:
    """自定义分册：已有（一）的正文小标题不改号；与目录同名的 **标题** 剥掉以免盖住开篇。"""
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (
                2,
                "一、 项目总体概况",
                "**（一）项目总体概况**\n\n宿迁市农村公路开篇。\n\n**（二）八条道路工程特征与检测重点**\n\n表1说明。",
                "n-overview",
            ),
        ],
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            number_body_subtitles=True,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "宿迁市农村公路开篇。" in texts
    assert "（二）八条道路工程特征与检测重点" in texts
    assert "1、 项目总体概况" not in texts
    assert texts.count("一、 项目总体概况") == 1


def test_docx_strips_promoted_and_l4_duplicate_bold_titles() -> None:
    """分册升格后：三、/1. 目录题下不再重复 1、 同文小标题。"""
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (2, "三、 检测工作范围与内容理解", "**（三）检测工作范围与内容理解**\n", "n-p"),
            (
                3,
                "1. 核心检测服务内容",
                "**1. 核心检测服务内容**\n\n本标段检测范围覆盖材料进场。",
                "n-c",
            ),
        ],
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            number_body_subtitles=True,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert texts == [
        "三、 检测工作范围与内容理解",
        "1. 核心检测服务内容",
        "本标段检测范围覆盖材料进场。",
    ]


def test_docx_strips_heading_when_colon_differs() -> None:
    """目录带冒号、正文无冒号时仍视为同题，不重复输出。"""
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (
                3,
                "3. 第三阶段：数据分析与评价",
                "**3. 第三阶段 数据分析与评价**\n\n数据分析按路线进行。",
                "n-stage",
            ),
            (
                3,
                "4. 第四阶段：报告出具",
                "**4. 第四阶段 报告出具**\n\n报告按授权签发。",
                "n-report",
            ),
        ],
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            number_body_subtitles=True,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert texts == [
        "3. 第三阶段：数据分析与评价",
        "数据分析按路线进行。",
        "4. 第四阶段：报告出具",
        "报告按授权签发。",
    ]


def test_docx_strips_near_duplicate_numbered_headings() -> None:
    """同序号近义标题（混杂 vs 并存）只保留目录行。"""
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (
                3,
                "2. 多等级公路混杂的差异化检测要求",
                "**2. 多技术等级并存的检测要求**\n\n按等级分段判定。",
                "n-mix",
            ),
        ],
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            number_body_subtitles=True,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert texts == [
        "2. 多等级公路混杂的差异化检测要求",
        "按等级分段判定。",
    ]
    assert "多技术等级并存的检测要求" not in "".join(texts)


def test_docx_keeps_distinct_short_numbered_titles() -> None:
    """同序号但含义不同的短标题不得当作近义重题删掉。"""
    from app.integrations.docx_export import DocxExportOptions

    doc = build_project_docx(
        "测试项目",
        [
            (
                3,
                "1. 路基工程",
                "**1. 路面工程**\n\n压实度按区段统计。",
                "n-road",
            ),
        ],
        options=DocxExportOptions(
            include_static_toc=False,
            cover_enabled=False,
            chapter_section_break=False,
            number_body_subtitles=False,
        ),
    )
    texts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    assert "1. 路基工程" in texts
    assert "1. 路面工程" in texts
    assert "压实度按区段统计。" in texts
