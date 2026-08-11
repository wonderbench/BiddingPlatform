"""评分 HTML 表规则拆行 + 四分类（无付费 API）。"""

from __future__ import annotations

from app.domains.parse.score_table import (
    extract_prose_score_items,
    parse_score_tables,
    tech_titles_from_rows,
)
from tests.fixtures.parse_snippets import SCORE_TABLE_MD


def test_sample_score_table_classifies_10_24_66() -> None:
    result = parse_score_tables(SCORE_TABLE_MD)
    check = result["sum_check"]
    assert result["accepted"] is True
    assert check["quote"] == 10
    assert check["business"] == 24
    assert check["tech"] == 66
    assert check["ok"] is True
    tech = tech_titles_from_rows(result["rows"])
    assert len(tech) == 7
    assert "监理服务总体方案" in tech
    assert "人员配置方案" not in tech


def test_score_table_merges_continuation_row() -> None:
    """MinerU 跨页拆表：前列空、细则续写 → 并入上一条 detail。"""
    md = """
## 评分细则

<table>
<tr><td>评分因素</td><td>分值</td><td>评分细则</td></tr>
<tr><td>项目组成员</td><td>10</td><td>团队中有高级职称人员，（除项目</td></tr>
<tr><td></td><td></td><td>负责人外），每提供1人得2分。</td></tr>
<tr><td>项目成果</td><td>8</td><td>成果形式十分准确到位、内容非常全面且具有很强可操</td></tr>
<tr><td></td><td></td><td>作性，得8分；未提供不得分。</td></tr>
</table>
"""
    result = parse_score_tables(md)
    by_name = {r["name"]: r for r in result["rows"]}
    assert "项目组成员" in by_name
    detail = by_name["项目组成员"]["detail"]
    assert "除项目" in detail and "负责人外" in detail
    assert by_name["项目组成员"]["points"] == 10
    assert "可操作" in by_name["项目成果"]["detail"]
    assert len(result["rows"]) == 2


def test_score_table_accepts_max_min_columns() -> None:
    """「最大值/最小值」表头应被认作评分表。"""
    md = """
## 详细评审

<table>
<tr><td>评审项目</td><td>最大值</td><td>最小值</td></tr>
<tr><td>检测实施方案</td><td>24.00</td><td>0</td></tr>
<tr><td>质量保证措施</td><td>18.00</td><td>0</td></tr>
<tr><td>类似业绩</td><td>10.00</td><td>0</td></tr>
<tr><td>报价得分</td><td>10.00</td><td>0</td></tr>
<tr><td>人员配置</td><td>20.00</td><td>0</td></tr>
<tr><td>进度控制</td><td>18.00</td><td>0</td></tr>
</table>
"""
    result = parse_score_tables(md)
    assert result["table_count"] >= 1
    assert result["row_count"] >= 5
    assert result["accepted"] or result["accepted_partial"]
    names = {r["name"] for r in result["rows"]}
    assert "检测实施方案" in names
    by_name = {r["name"]: r for r in result["rows"]}
    assert by_name["检测实施方案"]["points"] == 24.0


def test_three_col_score_detail_not_treated_as_max_min() -> None:
    """经典「因素|分值|细则」不得因细则含数字被改成评分区间。"""
    md = """
## 评分标准

<table>
<tr><td>评分因素</td><td>分值</td><td>评分细则</td></tr>
<tr><td>技术方案</td><td>20</td><td>优得20分；良得10分；一般得5分</td></tr>
<tr><td>进度计划</td><td>15</td><td>完整得15分；基本完整得10分</td></tr>
<tr><td>报价得分</td><td>10</td><td>按公式计分</td></tr>
<tr><td>类似业绩</td><td>20</td><td>每项5分，最高20分</td></tr>
<tr><td>质量控制</td><td>20</td><td>措施完善得20分</td></tr>
<tr><td>安全控制</td><td>15</td><td>措施完善得15分</td></tr>
</table>
"""
    result = parse_score_tables(md)
    by_name = {r["name"]: r for r in result["rows"]}
    assert by_name["技术方案"]["points"] == 20
    assert "评分区间" not in (by_name["技术方案"]["detail"] or "")
    assert "优得20分" in by_name["技术方案"]["detail"]
    assert by_name["进度计划"]["points"] == 15
    assert "完整得15分" in by_name["进度计划"]["detail"]


def test_prose_score_items_from_factor_list() -> None:
    text = """
## 评分标准

检测实施方案：24.00分
质量保证措施：18分
进度计划（10分）
"""
    rows = extract_prose_score_items(text)
    names = {r["name"]: r["points"] for r in rows}
    assert names.get("检测实施方案") == 24.0
    assert names.get("质量保证措施") == 18.0
    assert names.get("进度计划") == 10.0
