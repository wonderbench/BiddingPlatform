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


def test_procurement_scope_section_body_not_shell_headings() -> None:
    """磋商「项目需求」章：小节标题须挂正文，禁止空壳「工作任务 项目背景」。"""
    md = """
## 第四章 项目需求

## 一、项目背景

背景说明：落实安全生产治本攻坚。

## 二、项目内容

分包一：对南京、无锡实施检查；分包二：对徐州、连云港实施检查。

## 1、检查对象

各设区市管养普通国省道不少于10%里程路段。

## 2、检查内容

1.公路管理部门安全监管责任与管理体系建设

2.现场实体安全管理情况

## 3、检查方式

1.第一轮全面检查：全覆盖内业核查+现场实地检查；

2.第二轮整改“回头看”：抽查整改落实情况。

## 五、项目成果

1、《全省安全监督检查工作报告》

2、《风险和隐患清单及整改建议》

## 六、付款方式

（1）合同签订后支付50%；
（2）第一轮检查后支付30%；
（3）验收后支付20%。
"""
    scope = extract_procurement_scope(md)
    titles = [i["title"] for i in scope["items"]]
    cats = {i["title"][:20]: i["category"] for i in scope["items"]}
    # 空壳小节名不得单独成条
    assert "项目背景" not in titles
    assert "项目内容" not in titles
    assert "检查对象" not in titles
    assert "付款方式" not in titles
    # 正文进入可见 title / summary
    assert scope.get("summary") and "治本攻坚" in (scope.get("summary") or "")
    assert any("南京" in t or "分包" in t for t in titles)
    assert any("10%" in t or "检查对象" in t for t in titles)
    assert any("第一轮全面检查" in t for t in titles)
    assert any("工作报告" in t for t in titles)
    assert any(i["category"] == "deliverable" for i in scope["items"])
    assert any(i["category"] == "commercial" and "50%" in (i.get("detail") or i["title"]) for i in scope["items"])
