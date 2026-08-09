"""批量编写方向匹配：仅按 chapter_key，禁止标题/下标猜绑。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.outline.handlers import _apply_directions_llm


def test_apply_directions_matches_by_chapter_key() -> None:
    directions = [
        SimpleNamespace(title="第一章", chapter_key="k1", content_md=""),
        SimpleNamespace(title="第二章", chapter_key="k2", content_md=""),
    ]
    raw_items = [
        {"chapter_key": "k2", "title": "第二章", "content": "内容二"},
        {"chapter_key": "k1", "title": "第一章", "content": "内容一"},
    ]
    updated = _apply_directions_llm(directions, raw_items)  # type: ignore[arg-type]
    assert updated == 2
    assert directions[0].content_md == "内容一"
    assert directions[1].content_md == "内容二"


def test_apply_directions_ignores_title_only_reorder() -> None:
    directions = [
        SimpleNamespace(title="第一章", chapter_key="k1", content_md=""),
        SimpleNamespace(title="第二章", chapter_key="k2", content_md=""),
    ]
    raw_items = [
        {"title": "第二章", "content": "内容二"},
        {"title": "第一章", "content": "内容一"},
    ]
    updated = _apply_directions_llm(directions, raw_items)  # type: ignore[arg-type]
    assert updated == 0
    assert directions[0].content_md == ""
    assert directions[1].content_md == ""
