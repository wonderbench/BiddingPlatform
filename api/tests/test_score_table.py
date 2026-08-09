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
