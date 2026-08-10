"""多标段识别与清单 attachment 锚点（零 LLM）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domains.parse.boq_extract import extract_boq_items
from app.domains.parse.lot_extract import extract_lots_heuristic
from app.domains.parse.structure import extract_structure_from_markdown

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REAL_MD_3A7D = list(
    (_REPO_ROOT / "data" / "files" / "projects").glob("3a7d7671-*/parse_mineru_*.md")
)

_INLINE = """
第一标段（黄埭片区）：人民币壹佰元（￥：100.00）
第二标段（东桥片区）：人民币贰佰元（￥：200.00）
注：本项目采购分为两个标段，投标人可以选择多个标段进行投标，中标标段数量不超过一个。按标段号顺序开标。
1、第一标段（黄埭片区）：详见附件1。
2、第二标段（东桥片区）：详见附件2。

**附件1：某某（黄埭片区）清单及单价最高限价**
<table>
<tr><td>序号</td><td>项目名称</td><td>计量单位</td><td>工程量</td><td>最高限价单价</td></tr>
<tr><td>1</td><td>标志板维修</td><td>块</td><td>46</td><td>231.20</td></tr>
</table>

**附件2：某某（东桥片区）清单及单价最高限价**
<table>
<tr><td>序号</td><td>项目名称</td><td>计量单位</td><td>工程量</td><td>最高限价单价</td></tr>
<tr><td>1</td><td>标志板维修</td><td>块</td><td>10</td><td>200.00</td></tr>
</table>
"""


def test_lots_and_attachment_inline() -> None:
    result = extract_structure_from_markdown(_INLINE)
    ov = result["overview"]
    lots = ov["lots"]
    assert len(lots) == 2
    assert lots[0]["name"].startswith("第一标段")
    assert lots[0]["attachment"] == "附件1"
    assert lots[1]["attachment"] == "附件2"
    assert ov["lot_rules"] and "中标标段数量不超过一个" in ov["lot_rules"]
    assert ov["selected_lot_id"] is None

    items = result["boq_items"]
    assert len(items) == 2
    assert items[0]["attachment"] == "附件1"
    assert items[0]["qty"] == "46"
    assert items[1]["attachment"] == "附件2"
    assert items[1]["qty"] == "10"


def test_package_lots_from_budget_lines() -> None:
    """磋商「分包N + 人民币」预算行 → lots（无伪造附件）。"""
    md = """
预算金额：人民币57.2万元；
最高限价：人民币57万元，其中：
分包1 人民币28.5 万元；
分包2 人民币28.5 万元。
分包1：南京、无锡、常州。
分包2：徐州、连云港、淮安。
"""
    meta = extract_lots_heuristic(md)
    lots = meta["lots"]
    assert meta["lot_source"] == "budget_lines"
    assert len(lots) == 2
    assert lots[0]["name"] == "分包1"
    assert lots[0]["budget"] == "28.5"
    assert lots[0]["attachment"] is None
    assert lots[0]["brief"] and "南京" in lots[0]["brief"]
    assert lots[1]["name"] == "分包2"
    assert lots[1]["budget"] == "28.5"



def test_boq_items_attachment_inline_fixture() -> None:
    items = extract_boq_items(_INLINE)
    assert items[0]["attachment"] == "附件1"


@pytest.mark.skipif(not _REAL_MD_3A7D, reason="无 3a7d7671 落盘样例")
def test_huangdai_lots_and_attachment_split() -> None:
    text = _REAL_MD_3A7D[0].read_text(encoding="utf-8", errors="replace")
    lot_meta = extract_lots_heuristic(text)
    lots = lot_meta["lots"]
    assert len(lots) == 2
    assert lots[0]["attachment"] == "附件1"
    assert lots[1]["attachment"] == "附件2"

    items = extract_boq_items(text)
    a1 = [i for i in items if i.get("attachment") == "附件1"]
    a2 = [i for i in items if i.get("attachment") == "附件2"]
    assert len(a1) >= 100
    assert len(a2) >= 100
    # 两片区都有「标志板维修」，靠 attachment 区分
    assert any(i.get("name") == "标志板维修" for i in a1)
    assert any(i.get("name") == "标志板维修" for i in a2)
