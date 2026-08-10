"""评分表门禁、否决独立通道、采购需求范围（无付费 API）。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.parse.completeness import apply_parse_completeness
from app.domains.parse.enums import ParseStatus
from app.domains.parse.evidence_pack import merge_facts
from app.domains.parse.procurement_scope import extract_procurement_scope
from app.domains.parse.score_extract import enrich_structure_with_llm_scores
from app.domains.parse.score_table import parse_score_tables
from app.domains.parse.veto_extract import extract_veto_rules
from tests.fixtures.parse_snippets import PROCUREMENT_MD, QUANTITY_TABLE_MD, SCORE_TABLE_MD


def test_score_table_accepted_and_classifies() -> None:
    result = parse_score_tables(SCORE_TABLE_MD)
    assert result["accepted"] is True
    assert result["sum_check"]["tech"] == 66
    assert result["sum_check"]["business"] == 24
    assert result["sum_check"]["quote"] == 10


def test_quantity_table_not_accepted_as_scores() -> None:
    result = parse_score_tables(QUANTITY_TABLE_MD)
    assert result["accepted"] is False
    assert result["row_count"] == 0


def test_table_path_still_extracts_veto() -> None:
    out = enrich_structure_with_llm_scores(
        db=SimpleNamespace(),
        user_id=None,
        markdown_text=SCORE_TABLE_MD,
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="light",
    )
    assert out["quality"]["score_extract"] == "table"
    assert len(out["scores"]) == 11
    assert out["veto"], "表规则成功后仍应抽到否决条款"
    assert out["quality"].get("veto_extract") == "rule"


def test_rule_facts_marks_partial() -> None:
    structure = {
        "overview": {"summary": "启发式", "facts": {"project_no": "X"}},
        "scores": [{"name": "a", "points": 10}],
        "quality": {"overview_extract": "rule_facts", "score_extract": "table"},
    }
    assert apply_parse_completeness(structure) == ParseStatus.PARTIAL.value
    assert "overview_ai_incomplete" in structure["quality"]["completeness_reasons"]


def test_merge_facts_overlay_overrides_budget_unit() -> None:
    merged = merge_facts({"budget": "444600.00"}, {"budget": "444600.00元"})
    assert merged["budget"] == "444600.00元"
    # 纯数字保持未知单位，禁止默认补「元」
    auto = merge_facts({}, {"budget": "444600.00"})
    assert auto["budget"] == "444600.00"


def test_completeness_facts_error_not_masked_by_summary() -> None:
    structure = {
        "overview": {"summary": "摘要成功", "summary_source": "llm", "facts": {}},
        "scores": [{"name": "a", "points": 10}],
        "quality": {
            "overview_extract": "llm",
            "overview_facts_error": "概况事实因输出长度截断不完整",
            "score_extract": "table",
        },
    }
    assert apply_parse_completeness(structure) == ParseStatus.PARTIAL.value
    assert "overview_facts_failed" in structure["quality"]["completeness_reasons"]


def test_procurement_scope_extracts_work_items() -> None:
    scope = extract_procurement_scope(PROCUREMENT_MD)
    assert scope["summary"] and "检查井" in scope["summary"]
    titles = [i["title"] for i in scope["items"] if isinstance(i, dict)]
    assert any("开工报告" in t for t in titles)
    assert any(i.get("kind") == "work_task" for i in scope["items"])
    assert extract_veto_rules("供应商弄虚作假的，按废标处理。")
    # 政府采购磋商常见「无效响应」
    assert extract_veto_rules("不提供承诺函按无效响应处理。")
