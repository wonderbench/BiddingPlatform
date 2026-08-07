"""评分响应索引表组装。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.export.score_index import build_score_index_rows
from app.domains.outline.repository import OutlineRepository


def test_build_score_index_rows_maps_refs_and_unmapped() -> None:
    scores = [
        {"id": "s1", "name": "技术方案", "points": 30},
        {"id": "s2", "name": "售后服务", "points": 10},
    ]
    flat = [
        SimpleNamespace(
            id="n1",
            title="第一章 技术",
            score_refs_json='["s1"]',
        ),
        SimpleNamespace(
            id="n2",
            title="第二节 实施",
            score_refs_json='["s1"]',
        ),
    ]
    rows = build_score_index_rows(
        scores,
        flat,
        load_score_refs=OutlineRepository.loads_score_refs,
    )
    assert len(rows) == 2
    assert rows[0]["name"] == "技术方案"
    assert rows[0]["chapters"] == "第一章 技术；第二节 实施"
    assert rows[0]["bookmark"] == "outline_n1"
    assert rows[1]["name"] == "售后服务"
    assert rows[1]["chapters"] == "（未映射）"
    assert rows[1]["bookmark"] is None


def test_outline_bookmark_name_strips_hyphens() -> None:
    from app.domains.export.score_index import outline_bookmark_name

    assert outline_bookmark_name("a1b2-c3d4") == "outline_a1b2_c3d4"
