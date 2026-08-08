"""评分覆盖：技术方案类 vs 材料类。"""

from __future__ import annotations

from app.domains.outline.chapter_titles import is_scheme_score_name
from app.domains.outline.score_coverage import ScoreCoverage


def test_is_scheme_score_name_table() -> None:
    assert is_scheme_score_name("质量控制制度及保障措施") is True
    assert is_scheme_score_name("价格分") is False
    assert is_scheme_score_name("投标单位体系认证情况") is False
    assert is_scheme_score_name("项目技术负责人") is False
    assert is_scheme_score_name("拟投入本项目的车辆情况") is False


def test_score_coverage_scheme_fields_in_dict() -> None:
    cov = ScoreCoverage(
        total=18,
        mapped=12,
        unmapped_ids=["a", "b"],
        scheme_total=12,
        scheme_mapped=12,
        material_unmapped=[{"id": "a", "name": "价格分"}],
    )
    d = cov.to_dict()
    assert d["scheme_total"] == 12
    assert d["scheme_mapped"] == 12
    assert d["scheme_coverage"] == 1.0
    assert d["material_unmapped"][0]["name"] == "价格分"
    assert cov.scheme_coverage_ratio == 1.0
