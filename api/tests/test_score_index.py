"""评分响应索引表组装。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.export.score_index import build_score_index_rows
from app.domains.outline.repository import OutlineRepository


def test_build_score_index_rows_maps_refs_and_unmapped() -> None:
    scores = [
        {"id": "s1", "name": "技术方案", "points": 30},
        {"id": "s2", "name": "售后服务", "points": 10},
        {"id": "s3", "name": "类似项目业绩", "points": 5},
    ]
    flat = [
        SimpleNamespace(
            id="n1",
            title="第一章 技术",
            level=1,
            score_refs_json='["s1"]',
        ),
        SimpleNamespace(
            id="n2",
            title="第二节 实施",
            level=2,
            score_refs_json='["s1"]',
        ),
    ]
    rows = build_score_index_rows(
        scores,
        flat,
        load_score_refs=OutlineRepository.loads_score_refs,
    )
    assert len(rows) == 3
    assert rows[0]["name"] == "技术方案"
    # 仅保留最高级（level=1），不串子孙
    assert rows[0]["chapters"] == "第一章 技术"
    assert rows[0]["bookmark"] == "outline_n1"
    assert rows[1]["name"] == "售后服务"
    assert rows[1]["chapters"] == "（未映射）"
    assert rows[1]["bookmark"] is None
    assert rows[2]["chapters"] == "商务文件"
    assert rows[2]["bookmark"] is None


def test_outline_bookmark_name_strips_hyphens() -> None:
    from app.domains.export.score_index import outline_bookmark_name

    assert outline_bookmark_name("a1b2-c3d4") == "outline_a1b2c3d4"


def test_outline_bookmark_name_uuid_within_word_limit() -> None:
    from app.domains.export.score_index import outline_bookmark_name

    name = outline_bookmark_name("550e8400-e29b-41d4-a716-446655440000")
    assert name == "outline_550e8400e29b41d4a716446655440000"
    assert len(name) == 40
    assert name == name[:40]
