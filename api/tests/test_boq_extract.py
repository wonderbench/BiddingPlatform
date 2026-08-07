"""工程量清单 HTML 表抽取（落盘样例可测，无付费 API）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domains.parse.boq_extract import extract_boq_from_markdown, extract_boq_items
from app.domains.parse.structure import extract_structure_from_markdown

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REAL_MD_CANDIDATES = list(
    (_REPO_ROOT / "data" / "files" / "projects").glob("*/parse_mineru_*.md")
)
_REAL_MD_3A7D = list(
    (_REPO_ROOT / "data" / "files" / "projects").glob("3a7d7671-*/parse_mineru_*.md")
)

# 分组行用 colspan 合并；条目行含标志板维修
_INLINE_GROUPED_BOQ = """
**附件1：某某项目清单及单价最高限价**

<table>
<tr><td colspan="4"><p><strong>1、道路工程</strong></p></td><td colspan="2"></td></tr>
<tr><td>序号</td><td>项目名称</td><td>项目特征描述</td><td>计量单位</td><td>工程量</td><td>最高限价单价（元）</td></tr>
<tr><td colspan="6"><p>  道路沿线安全设施</p></td></tr>
<tr><td>1</td><td>标志板维修</td><td>路名牌维修、安装</td><td>块</td><td>46</td><td>231.20</td></tr>
<tr><td>2</td><td>标线</td><td>热熔标线</td><td>m2</td><td>2500</td><td>49.89</td></tr>
</table>
"""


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
    # 标准 GFM 表头分隔行
    assert "| --- |" in text or "|---|" in text.replace(" ", "")
    assert text.lstrip().startswith("###") or "### " in text


def test_extract_boq_items_inline_group_colspan() -> None:
    items = extract_boq_items(_INLINE_GROUPED_BOQ)
    assert items
    hit = next(i for i in items if i["name"] == "标志板维修")
    assert hit["group"] == "道路沿线安全设施"
    assert hit["unit"] == "块"
    assert hit["qty"] == "46"
    assert hit["price"] == "231.20"
    assert hit["attachment"] == "附件1"


def test_structure_includes_boq() -> None:
    md = """# 第一章

**附件1：清单及单价最高限价**
<table><tr><td>序号</td><td>项目名称</td><td>工程量</td><td>最高限价单价</td></tr>
<tr><td>1</td><td>养护</td><td>1</td><td>100</td></tr></table>
"""
    result = extract_structure_from_markdown(md)
    assert result["boq"] and "养护" in result["boq"]
    assert result["quality"]["boq_chars"] > 0
    assert result["boq_items"]
    assert result["quality"]["boq_item_count"] == len(result["boq_items"])
    assert result["boq_items"][0]["name"] == "养护"


@pytest.mark.skipif(not _REAL_MD_CANDIDATES, reason="无本地 MinerU 落盘样例")
def test_real_mineru_md_has_boq_tables() -> None:
    text = _REAL_MD_CANDIDATES[0].read_text(encoding="utf-8", errors="replace")
    boq = extract_boq_from_markdown(text)
    assert boq
    assert "项目名称" in boq
    assert len(boq) > 200


@pytest.mark.skipif(not _REAL_MD_3A7D, reason="无 3a7d7671 MinerU 落盘样例")
def test_real_md_extract_boq_items_biaozhiban() -> None:
    text = _REAL_MD_3A7D[0].read_text(encoding="utf-8", errors="replace")
    items = extract_boq_items(text)
    assert len(items) > 10
    # 附件1/附件2 清单应抽到标志板维修
    hit = next(i for i in items if i.get("name") == "标志板维修")
    assert hit["group"] == "道路沿线安全设施"
    assert hit["unit"] == "块"
    assert hit["qty"] == "46"
    assert str(hit["price"]).startswith("231.20")
