"""outline.stream_peek 增量解析（无 LLM）。"""

from app.domains.outline.stream_peek import (
    finalize_direction_content,
    peek_direction_content,
    peek_preview_items,
)


def test_peek_direction_content_from_partial_json() -> None:
    partial = '{"content":"1. 概况\\n(1) 响应片区\\n(2) 预算'
    body = peek_direction_content(partial)
    assert "1. 概况" in body
    assert "(1) 响应片区" in body


def test_finalize_direction_content_complete_json() -> None:
    raw = '{"content":"1. A\\n(1) x\\n(2) y\\n2. B\\n(1) m\\n(2) n"}'
    assert finalize_direction_content(raw).startswith("1. A")


def test_peek_preview_items_partial_array() -> None:
    partial = '[{"title":"一、养护","level":1},{"title":"（一）清扫","level":2'
    items = peek_preview_items(partial)
    assert len(items) == 1
    assert items[0]["title"] == "一、养护"
    assert items[0]["level"] == 1


def test_peek_preview_items_complete_array() -> None:
    raw = '[{"title":"一、养护","level":1},{"title":"（一）清扫","level":2}]'
    items = peek_preview_items(raw)
    assert len(items) == 2
