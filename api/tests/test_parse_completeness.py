"""解析完成度与评分兜底目录（不实调 LLM）。"""

from __future__ import annotations

from app.domains.parse.completeness import apply_parse_completeness
from app.domains.parse.enums import ParseStatus
from app.domains.parse.handlers import _fill_tech_dir_from_scores


def test_completeness_partial_on_empty_scores_after_llm() -> None:
    structure = {
        "overview": {"summary": "x" * 100, "summary_source": "llm"},
        "scores": [],
        "quality": {
            "score_extract": "llm",
            "score_count": 0,
            "overview_extract": "llm",
            "overview_region_chars": 2000,
        },
    }
    status = apply_parse_completeness(structure)
    assert status == ParseStatus.PARTIAL.value
    assert structure["quality"]["completeness"] == "partial"
    assert "empty_scores" in structure["quality"]["completeness_reasons"]


def test_completeness_ok_when_scores_present() -> None:
    structure = {
        "overview": {"summary": "ok", "summary_source": "llm"},
        "scores": [{"name": "方案", "points": 10}],
        "quality": {
            "score_extract": "llm",
            "overview_extract": "llm",
            "overview_region_chars": 2000,
        },
    }
    status = apply_parse_completeness(structure)
    assert status == ParseStatus.SUCCEEDED.value
    assert structure["quality"]["completeness"] == "ok"


def test_boq_empty_alone_not_partial() -> None:
    structure = {
        "overview": {"summary": "ok", "summary_source": "llm"},
        "scores": [{"name": "方案", "points": 10}],
        "quality": {
            "score_extract": "llm",
            "overview_extract": "llm",
            "overview_region_chars": 2000,
            "boq_item_count": 0,
        },
    }
    assert apply_parse_completeness(structure) == ParseStatus.SUCCEEDED.value


def test_failed_score_extract_marks_empty_scores() -> None:
    structure = {
        "overview": {"summary": "x" * 100, "summary_source": "llm"},
        "scores": [],
        "quality": {"score_extract": "failed", "overview_extract": "llm"},
    }
    assert apply_parse_completeness(structure) == ParseStatus.PARTIAL.value
    assert "empty_scores" in structure["quality"]["completeness_reasons"]


def test_missing_primary_scope_for_supervision() -> None:
    """监理检测类已跑概况但无采购需求 → partial。"""
    structure = {
        "detected_biz_type": "监理检测",
        "overview": {"summary": "ok", "summary_source": "llm"},
        "scores": [{"name": "方案", "points": 10}],
        "quality": {
            "score_extract": "llm",
            "overview_extract": "llm",
            "overview_region_chars": 2000,
        },
    }
    assert apply_parse_completeness(structure) == ParseStatus.PARTIAL.value
    assert "missing_primary_scope" in structure["quality"]["completeness_reasons"]


def test_fill_tech_dir_from_scores() -> None:
    structure = {
        "overview": {"tech_dir": []},
        "scores": [
            {"name": "监理服务总体方案", "points": 20},
            {"name": "进度控制", "points": 10},
            {"name": "监理服务总体方案", "points": 20},
        ],
        "quality": {},
    }
    out = _fill_tech_dir_from_scores(structure)
    assert out["overview"]["tech_dir"] == ["监理服务总体方案", "进度控制"]
    assert out["overview"]["tech_dir_source"] == "score_items"
    assert out["quality"]["tech_dir_extract"] == "from_scores"
