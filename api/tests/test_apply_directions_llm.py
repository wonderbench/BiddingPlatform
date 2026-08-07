"""批量编写方向匹配：标题优先于索引。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.outline.handlers import _apply_directions_llm


def test_apply_directions_prefers_title_when_reordered() -> None:
    directions = [
        SimpleNamespace(title="第一章", content_md=""),
        SimpleNamespace(title="第二章", content_md=""),
    ]
    raw_items = [
        {"title": "第二章", "content": "内容二"},
        {"title": "第一章", "content": "内容一"},
    ]
    updated = _apply_directions_llm(directions, raw_items)  # type: ignore[arg-type]
    assert updated == 2
    assert directions[0].content_md == "内容一"
    assert directions[1].content_md == "内容二"
