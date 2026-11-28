"""S2-2 导出 DOCX 结构回归：以主链真实产物（目录 + 正文）为输入，用 python-docx 反读。

只断言导出代码有意控制的结构：标题样式与先后、正文字体/行距默认值、
Markdown 表格 → Word 表格（含重复表头）、页码域、按一级章分册份数。
期望值取自导出默认配置解析（resolve_export_options），不硬编码。
"""

from __future__ import annotations

import re
from io import BytesIO

from docx import Document
from docx.enum.text import WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Pt
from fastapi.testclient import TestClient

from app.domains.export.handlers import _to_docx_options
from app.domains.export.options import options_to_payload, resolve_export_options
from tests.test_e2e_main_path import (  # noqa: F401  (fixtures 经导入注册)
    OUTLINE_L1,
    TABLE_LEAF_TITLE,
    FakeLlm,
    client,
    drive_until_write,
    fake_llm,
)

_HEADING_RE = re.compile(r"^Heading (\d)$")


def _heading_pairs(doc: Document) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for p in doc.paragraphs:
        m = _HEADING_RE.match(p.style.name)
        if m:
            out.append((int(m.group(1)), p.text))
    return out


def _has_page_field(part_xml: str) -> bool:
    return bool(re.search(r"<w:instrText[^>]*>\s*PAGE\s*</w:instrText>", part_xml))


def test_default_export_structure(client: TestClient, fake_llm: FakeLlm) -> None:
    flow = drive_until_write(client)
    nodes = flow.nodes  # type: ignore[attr-defined]
    (data,) = flow.export()
    doc = Document(BytesIO(data))
    expected = _to_docx_options(options_to_payload(resolve_export_options(None)))

    # 1. 目录节点（一至三级）以 Word 标题样式按先序出现，样式级别 = 目录级别
    want = [(n["level"], n["title"]) for n in nodes if n["level"] <= 3]
    assert [lv for lv, _ in want if lv == 1] and [lv for lv, _ in want if lv == 2]
    assert _heading_pairs(doc) == want
    assert [t for lv, t in want if lv == 1] == OUTLINE_L1
    # 目录/评分索引等前置标题不使用大纲标题样式
    assert all(p.style.name == "Normal" for p in doc.paragraphs if p.text.strip() == "目录")

    # 2. 标题样式取默认预设（字体/字号/对齐）
    for level, (font_cn, size_pt, align) in enumerate(
        (expected.heading_h1, expected.heading_h2, expected.heading_h3), start=1
    ):
        style = doc.styles[f"Heading {level}"]
        assert style.element.rPr.rFonts.get(qn("w:eastAsia")) == font_cn
        assert style.font.size == Pt(size_pt)
        assert style.paragraph_format.alignment is not None
        assert {0: "left", 1: "center", 2: "right"}[int(style.paragraph_format.alignment)] == align

    # 3. 正文字体 / 行距 = 默认预设
    normal = doc.styles["Normal"]
    assert normal.element.rPr.rFonts.get(qn("w:eastAsia")) == expected.font_cn
    assert normal.font.size == Pt(expected.body_font_size_pt)
    assert normal.paragraph_format.line_spacing_rule == WD_LINE_SPACING.MULTIPLE
    assert normal.paragraph_format.line_spacing == expected.line_height
    body = next(p for p in doc.paragraphs if "拟按" in p.text)
    assert body.style.name == "Normal"
    assert body.paragraph_format.line_spacing == expected.line_height
    run = body.runs[0]
    assert run.font.size == Pt(expected.body_font_size_pt)
    assert run._element.rPr.rFonts.get(qn("w:eastAsia")) == expected.font_cn
    assert abs(doc.sections[0].left_margin.mm - expected.margin_left_mm) < 0.1

    # 4. Markdown 表格 → 真正的 Word 表格，首行为重复表头
    tables = [t for t in doc.tables if [c.text for c in t.rows[0].cells] == ["岗位", "人数", "职责"]]
    assert len(tables) == 1, f"含表格的叶子「{TABLE_LEAF_TITLE}」应导出为 1 个 Word 表格"
    table = tables[0]
    assert len(table.rows) == 3
    assert [c.text for c in table.rows[1].cells] == ["项目经理", "1", "统筹管理"]
    assert table.rows[0]._tr.trPr.find(qn("w:tblHeader")) is not None
    assert table.rows[1]._tr.trPr is None or table.rows[1]._tr.trPr.find(qn("w:tblHeader")) is None
    assert not any("| --- |" in p.text for p in doc.paragraphs), "表格分隔行不应作为正文漏出"

    # 5. 默认开启页码：页脚含 PAGE 域
    assert expected.page_numbers is True
    assert _has_page_field(doc.sections[0].footer._element.xml)


def test_export_option_variants_page_numbers_and_split(client: TestClient, fake_llm: FakeLlm) -> None:
    flow = drive_until_write(client)

    # 关闭页码 → 页脚无 PAGE 域
    (no_pn,) = flow.export({"page_numbers": False})
    doc = Document(BytesIO(no_pn))
    assert not any(_has_page_field(s.footer._element.xml) for s in doc.sections)

    # 页码格式 cn_page → 「第 PAGE 页」
    (cn_pn,) = flow.export({"page_number_format": "cn_page"})
    footer_text = Document(BytesIO(cn_pn)).sections[0].footer.paragraphs[0].text
    assert footer_text.startswith("第") and footer_text.endswith("页")

    # 按一级章分册：每个一级章一本 DOCX，页码保留，且各册含对应章题
    volumes = flow.export({"split_by_l1": True})
    assert len(volumes) == len(OUTLINE_L1)
    for title, blob in zip(OUTLINE_L1, volumes, strict=True):
        vdoc = Document(BytesIO(blob))
        assert any(p.text == title for p in vdoc.paragraphs), title
        assert _has_page_field(vdoc.sections[0].footer._element.xml)
        for other in OUTLINE_L1:
            if other != title:
                assert not any(p.text == other for p in vdoc.paragraphs)
