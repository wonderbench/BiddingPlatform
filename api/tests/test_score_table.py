"""评分 HTML 表规则拆行 + 四分类（无付费 API）。"""

from __future__ import annotations

from app.domains.parse.score_table import parse_score_tables, tech_titles_from_rows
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
