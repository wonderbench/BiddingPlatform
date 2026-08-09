"""评分 HTML 表规则拆行 + 四分类（无付费 API）。"""

from __future__ import annotations

from pathlib import Path

from app.domains.parse.score_table import parse_score_tables, tech_titles_from_rows

_SAMPLE = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "files"
    / "projects"
    / "597f9155-11cd-4be9-8252-1369796c358f"
    / "parse_mineru_d1665b1b.md"
)


def test_sample_score_table_classifies_10_24_66() -> None:
    assert _SAMPLE.is_file()
    result = parse_score_tables(_SAMPLE.read_text(encoding="utf-8"))
    check = result["sum_check"]
    assert check["quote"] == 10
    assert check["business"] == 24
    assert check["tech"] == 66
    assert check["ok"] is True
    tech = tech_titles_from_rows(result["rows"])
    assert len(tech) == 7
    assert "监理服务总体方案" in tech
    assert "人员配置方案" not in tech
