"""方向草稿初始化：Job 重试回填已有内容，避免整段重跑。"""

from __future__ import annotations

from app.domains.outline.handlers import (
    _DraftDirection,
    _draft_directions_all_structured,
    _init_direction_drafts,
)
from app.domains.outline.direction_structure import direction_content_is_structured


STRUCTURED = (
    "1. 项目概况与核心需求认知\n"
    "(1) 阐述对本标段范围的理解。\n"
    "(2) 分析合同期限与结算机制。\n"
    "2. 作业内容深度解析\n"
    "(1) 梳理关键工艺要点。\n"
    "(2) 明确时限响应要求。\n"
    "3. 工程量清单关键工序响应\n"
    "(1) 针对道路工程分析铣刨。\n"
    "(2) 针对排水工程阐述管线。\n"
    "4. 资源配置与硬性指标响应\n"
    "(1) 响应人员与社保要求。\n"
    "(2) 落实车辆配备。\n"
)


class _FakeRepo:
    def list_directions(self, _project_id: str) -> list:
        return []


def test_init_direction_drafts_reuses_prior_structured_content() -> None:
    assert direction_content_is_structured(STRUCTURED)
    prior = [
        {
            "id": "d1",
            "sort": 0,
            "title": "第一章",
            "content_md": STRUCTURED,
            "chapter_key": "k1",
        },
        {
            "id": "d2",
            "sort": 1,
            "title": "第二章",
            "content_md": "",
            "chapter_key": "k2",
        },
    ]
    drafts = _init_direction_drafts(
        {"chapter_titles": ["第一章", "第二章", "第三章"]},
        _FakeRepo(),  # type: ignore[arg-type]
        "proj",
        prior_drafts=prior,
    )
    assert len(drafts) == 3
    assert drafts[0].content_md == STRUCTURED
    assert drafts[0].chapter_key == "k1"
    assert drafts[0].id == "d1"
    assert drafts[1].chapter_key == "k2"
    assert drafts[1].content_md == ""
    assert drafts[2].content_md == ""
    assert drafts[2].chapter_key  # 新分配


def test_draft_directions_all_structured_helper() -> None:
    ok = [
        _DraftDirection(id="1", sort=0, title="A", content_md=STRUCTURED, chapter_key="k"),
        _DraftDirection(id="2", sort=1, title="B", content_md=STRUCTURED, chapter_key="k2"),
    ]
    assert _draft_directions_all_structured(ok)
    ok[1].content_md = "短"
    assert not _draft_directions_all_structured(ok)
    assert not _draft_directions_all_structured([])
