"""工程量清单 HTML 表抽取（落盘样例可测，无付费 API）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domains.parse.boq_extract import extract_boq_from_markdown
from app.domains.parse.structure import extract_structure_from_markdown

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REAL_MD_CANDIDATES = list(
    (_REPO_ROOT / "data" / "files" / "projects").glob("*/parse_mineru_*.md")
)


def test_extract_boq_from_inline_table() -> None:
    md = """
**附件1：某某项目清单及单价最高限价**

<table><tr><td>序号</td><td>项目名称</td><td>计量单位</td><td>工程量</td><td>最高限价单价（元）</td></tr>
<tr><td>1</td><td>标志板维修</td><td>块</td><td>46</td><td>231.20</td></tr>
<tr><td>2</td><td>标线</td><td>m2</td><td>2500</td><td>49.89</td></tr></table>
"""
    text = extract_boq_from_markdown(md)
    assert "标志板维修" in text
    assert "项目名称" in text
    assert "附件1" in text


def test_structure_includes_boq() -> None:
    md = """# 第一章

**附件1：清单及单价最高限价**
<table><tr><td>序号</td><td>项目名称</td><td>工程量</td><td>最高限价单价</td></tr>
<tr><td>1</td><td>养护</td><td>1</td><td>100</td></tr></table>
"""
    result = extract_structure_from_markdown(md)
    assert result["boq"] and "养护" in result["boq"]
    assert result["quality"]["boq_chars"] > 0


@pytest.mark.skipif(not _REAL_MD_CANDIDATES, reason="无本地 MinerU 落盘样例")
def test_real_mineru_md_has_boq_tables() -> None:
    text = _REAL_MD_CANDIDATES[0].read_text(encoding="utf-8", errors="replace")
    boq = extract_boq_from_markdown(text)
    assert boq
    assert "项目名称" in boq
    assert len(boq) > 200
