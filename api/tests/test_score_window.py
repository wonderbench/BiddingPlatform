"""评分章节定位、分段与合并（不实调 LLM）。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.parse.score_extract import (
    _iter_score_chunks,
    _markdown_window_for_scores,
    _score_region_text,
    enrich_structure_with_llm_scores,
    merge_score_item_lists,
)
from app.integrations.llm.base import LlmResult, LlmUsage
from tests.fixtures.samples import HUANGDAI_MD


def test_score_window_prefers_anchor() -> None:
    head = "A" * 1000
    mid = "第六章评分标准\n技术方案 60 分\n"
    tail = "B" * 5000
    text = head + mid + tail
    window = _markdown_window_for_scores(text, limit=2000)
    assert "评分标准" in window
    assert "技术方案" in window


def test_score_region_prefers_atx_over_toc() -> None:
    md = """# 总目录

第六章评分标准\t40

# 第一章投标邀请函

正文。

# **第六章评分标准**

**二、评分标准**

1、养护维修工作总体了解程度：6分。
方案详细得6分；一般得4分；简单得2分。

2、进度计划：6分。
完整得6分。

附件1：清单及单价最高限价

<table><tr><td>1</td><td>标志板</td></tr></table>
"""
    region = _score_region_text(md)
    assert "第六章评分标准" in region
    assert "了解程度" in region
    assert "进度计划" in region
    # 不应夹带文首目录与清单表
    assert "\t40" not in region
    assert "标志板" not in region
    assert "原文截断" not in region


def test_iter_chunks_splits_long_region() -> None:
    body = "评分项HEAD\n" + ("细则文字。" * 2000) + "\n评分项TAIL"
    chunks = _iter_score_chunks(body, limit=800, overlap=100, max_chunks=20)
    assert len(chunks) >= 2
    assert "评分项HEAD" in chunks[0]
    assert "评分项TAIL" in chunks[-1]


def test_merge_prefers_longer_detail_without_truncation() -> None:
    a = [{"id": "1", "name": "了解程度", "detail": "得6分；…（原文截断，未见后续分档）", "points": 6}]
    b = [
        {
            "id": "2",
            "name": "了解程度",
            "detail": "方案详细得6分；一般得4分；简单得2分；其他不得分。",
            "points": 6,
        }
    ]
    merged = merge_score_item_lists(a, b)
    assert len(merged) == 1
    assert merged[0]["id"] == "1"
    assert "原文截断" not in merged[0]["detail"]
    assert "得4分" in merged[0]["detail"]


def test_light_tier_skips_llm(monkeypatch) -> None:
    called = {"n": 0}

    def _boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("light 档不应调用 LLM")

    monkeypatch.setattr(
        "app.domains.parse.score_extract.enrich.resolve_llm_for_user",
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


def test_quality_multi_chunk_calls_chat_per_piece(monkeypatch) -> None:
    calls = {"n": 0}
    import json
    import re
    import threading

    lock = threading.Lock()

    monkeypatch.setattr(
        "app.domains.parse.score_extract.enrich.SettingsAiRepository",
        lambda _db: SimpleNamespace(get_defaults=lambda _uid: None),
    )
    monkeypatch.setattr(
        "app.domains.parse.score_extract.enrich.resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_id="deepseek-v4-flash",
            base_url="https://example.test",
            api_key="sk-x",
            protocol="openai",
            model_ref="p:m",
        ),
    )

    def fake_chat(**kwargs: object) -> LlmResult:
        with lock:
            calls["n"] += 1
        messages = kwargs.get("messages") or []
        user = str(messages[-1].content if messages else "")
        m = re.search(r"第\s*(\d+)\s*/", user)
        assert m is not None
        idx = int(m.group(1))
        # 按段返回不同项，验证合并（不依赖完成顺序）
        if idx == 1:
            body = {"scores": [{"name": "项A", "points": 6, "detail": "A档完整"}], "veto": []}
        else:
            body = {
                "scores": [
                    {"name": "项A", "points": 6, "detail": "A档完整；续"},
                    {"name": "项B", "points": 4, "detail": "B完整"},
                ],
                "veto": [{"name": "弄虚作假", "detail": "废标"}],
            }
        return LlmResult(
            content=json.dumps(body, ensure_ascii=False),
            usage=LlmUsage(prompt_tokens=2, completion_tokens=3, total_tokens=5),
        )

    monkeypatch.setattr("app.domains.parse.llm_call.openai_compat.chat", fake_chat)
    monkeypatch.setattr(
        "app.domains.parse.score_extract.enrich.record_usage",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "app.domains.parse.score_extract.llm_chunks.record_parse_usage",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "app.domains.parse.score_extract.enrich._iter_score_chunks",
        lambda _region, **_k: ["chunk-one-padding-" + ("x" * 100), "chunk-two-padding-" + ("y" * 100)],
    )

    db = SimpleNamespace(get=lambda *_a, **_k: None)
    out = enrich_structure_with_llm_scores(
        db=db,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 第六章评分标准\n" + ("内容" * 50),
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
        project_id="p1",
        job_id="j1",
    )
    assert calls["n"] == 2
    assert out["quality"]["score_extract"] == "llm"
    assert out["quality"]["score_chunks"] == 2
    names = [s["name"] for s in out["scores"]]
    assert names == ["项A", "项B"]
    assert "续" in out["scores"][0]["detail"]
    assert out["veto"] and out["veto"][0]["name"] == "弄虚作假"


def test_real_md_score_region_covers_full_tiers() -> None:
    text = HUANGDAI_MD
    region = _score_region_text(text)
    assert 2000 < len(region) < 30000
    assert "第六章评分标准" in region
    assert "了解程度" in region
    assert "得6分" in region and "得4分" in region and "得2分" in region
    assert "标志板维修" not in region  # 清单应被附件边界裁掉
    assert "原文截断" not in region
    chunks = _iter_score_chunks(region)
    assert len(chunks) == 1  # 本样例评分章短，单段即可
