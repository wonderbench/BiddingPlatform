"""评分抽取窗口与 light 档跳过（不实调 LLM）。"""

from __future__ import annotations

from app.domains.parse.score_extract import (
    _markdown_window_for_scores,
    enrich_structure_with_llm_scores,
)


def test_score_window_prefers_anchor() -> None:
    head = "A" * 1000
    mid = "第六章评分标准\n技术方案 60 分\n"
    tail = "B" * 5000
    text = head + mid + tail
    window = _markdown_window_for_scores(text, limit=2000)
    assert "评分标准" in window
    assert "技术方案" in window


def test_light_tier_skips_llm(monkeypatch) -> None:
    called = {"n": 0}

    def _boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("light 档不应调用 LLM")

    monkeypatch.setattr(
        "app.domains.parse.score_extract.resolve_llm_for_user",
        _boom,
    )
    structure = {"overview": {}, "scores": [], "veto": [], "quality": {}}
    out = enrich_structure_with_llm_scores(
        db=None,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 测试\n评分标准",
        structure=structure,
        quality_tier="light",
    )
    assert called["n"] == 0
    assert out["quality"]["score_extract"] == "skipped_light"
