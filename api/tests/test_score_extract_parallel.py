"""评分分窗并行：仅 HTTP 并行，Usage/合并在主线程（零实调）。"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.domains.parse.score_extract import enrich as enrich_mod, llm_chunks as chunks_mod
from app.domains.parse.score_extract import enrich_structure_with_llm_scores
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.prompts.base import RenderedPrompt


def _resolved() -> SimpleNamespace:
    return SimpleNamespace(
        model_id="deepseek-v4-flash",
        base_url="https://example.invalid",
        api_key="sk-test",
        model_ref="p:m",
    )


def _patch_common(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        enrich_mod,
        "SettingsAiRepository",
        lambda _db: SimpleNamespace(get_defaults=lambda _uid: None),
    )
    monkeypatch.setattr(enrich_mod, "resolve_llm_for_user", lambda *_a, **_k: _resolved())
    monkeypatch.setattr(enrich_mod, "record_usage", lambda *_a, **_k: None)
    monkeypatch.setattr(chunks_mod, "record_parse_usage", lambda *_a, **_k: None)
    monkeypatch.setattr(
        enrich_mod,
        "_iter_score_chunks",
        lambda _region, **_k: [
            "chunk-a-" + ("x" * 80),
            "chunk-b-" + ("y" * 80),
            "chunk-c-" + ("z" * 80),
        ],
    )


def test_score_chunks_invoke_in_parallel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "3")
    get_settings.cache_clear()
    _patch_common(monkeypatch)

    lock = threading.Lock()
    active = 0
    peak = 0
    calls = 0

    def fake_invoke(*, resolved, rendered: RenderedPrompt):  # noqa: ARG001
        nonlocal active, peak, calls
        with lock:
            active += 1
            peak = max(peak, active)
            calls += 1
        time.sleep(0.15)
        with lock:
            active -= 1
        idx = rendered.messages[-1].content if rendered.messages else ""
        # 段号写在 prompt 中；返回可区分项
        name = "A" if "第 1/" in str(idx) else ("B" if "第 2/" in str(idx) else "C")
        from app.domains.parse.llm_schemas import ScoreExtractLlmOutput

        dto = ScoreExtractLlmOutput.model_validate(
            {"scores": [{"name": f"项{name}", "points": 1, "detail": name}], "veto": []}
        )
        # 走与生产相同的返回形状
        scores_raw = [item.model_dump(mode="json") for item in dto.scores]
        veto_raw = [item.model_dump(mode="json") for item in dto.veto]
        return (
            scores_raw,
            veto_raw,
            LlmResult(
                content="{}",
                usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            ),
            "pass",
        )

    monkeypatch.setattr(enrich_mod, "_invoke_score_chunk", fake_invoke)

    monkeypatch.setattr(chunks_mod, "_invoke_score_chunk", fake_invoke)

    out = enrich_structure_with_llm_scores(
        db=SimpleNamespace(get=lambda *_a, **_k: None),  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 第六章评分标准\n" + ("内容" * 40),
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
        project_id="p1",
        job_id="j1",
    )

    assert calls == 3
    assert peak >= 2
    # 并发由 peak>=2 证明；不再断言墙钟耗时（CI/本机负载下阈值会偶发失败）
    assert out["quality"]["score_extract"] == "llm"
    assert out["quality"]["score_chunks"] == 3
    assert out["quality"]["score_chunks_ok"] == 3
    names = [s["name"] for s in out["scores"]]
    # 按窗序合并，不因 as_completed 乱序
    assert names == ["项A", "项B", "项C"]
    get_settings.cache_clear()


def test_score_single_chunk_stays_serial(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "3")
    get_settings.cache_clear()
    _patch_common(monkeypatch)
    monkeypatch.setattr(
        enrich_mod,
        "_iter_score_chunks",
        lambda _region, **_k: ["only-one-chunk"],
    )

    invoke_calls = {"n": 0}
    chat_calls = {"n": 0}

    def fake_invoke(**_k):
        invoke_calls["n"] += 1
        raise AssertionError("单段不应走并行 invoke 路径以外的误用")

    def fake_chat_chunk(**_k):
        chat_calls["n"] += 1
        return (
            [{"name": "单", "points": 1, "detail": "d"}],
            [],
            LlmResult(
                content="{}",
                usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            ),
            SimpleNamespace(
                key="k",
                version="v",
                prompt_hash="h",
                input_chars=1,
                max_tokens=100,
                industry_profile_version=None,
            ),
            "pass",
        )

    monkeypatch.setattr(enrich_mod, "_invoke_score_chunk", fake_invoke)

    monkeypatch.setattr(chunks_mod, "_invoke_score_chunk", fake_invoke)
    monkeypatch.setattr(enrich_mod, "_chat_extract_chunk", fake_chat_chunk)

    out = enrich_structure_with_llm_scores(
        db=SimpleNamespace(get=lambda *_a, **_k: None),  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 评分标准\n短",
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
    )
    assert chat_calls["n"] == 1
    assert invoke_calls["n"] == 0
    assert out["quality"]["score_chunks"] == 1
    get_settings.cache_clear()


def test_score_chunk_failure_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()
    _patch_common(monkeypatch)
    monkeypatch.setattr(
        enrich_mod,
        "_iter_score_chunks",
        lambda _region, **_k: ["c1", "c2"],
    )

    def fake_invoke(*, resolved, rendered: RenderedPrompt):  # noqa: ARG001
        text = str(rendered.messages[-1].content if rendered.messages else "")
        if "第 1/" in text:
            raise LlmError("boom", code="llm_error")
        return (
            [{"name": "幸存", "points": 2, "detail": "ok"}],
            [],
            LlmResult(
                content="{}",
                usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            ),
            "pass",
        )

    monkeypatch.setattr(enrich_mod, "_invoke_score_chunk", fake_invoke)

    monkeypatch.setattr(chunks_mod, "_invoke_score_chunk", fake_invoke)

    out = enrich_structure_with_llm_scores(
        db=SimpleNamespace(get=lambda *_a, **_k: None),  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 评分标准\n" + ("x" * 50),
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
    )
    assert out["quality"]["score_chunks_ok"] == 1
    assert out["scores"][0]["name"] == "幸存"
    get_settings.cache_clear()


def test_score_chunk_parallelism_override_disables_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """嵌套 enrich 传 chunk_parallelism=1 时走串行窗。"""
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "3")
    get_settings.cache_clear()
    _patch_common(monkeypatch)

    invoke_calls = {"n": 0}
    chat_calls = {"n": 0}

    def fake_invoke(**_k):
        invoke_calls["n"] += 1
        raise AssertionError("override=1 不应走并行 invoke")

    def fake_chat_chunk(**_k):
        chat_calls["n"] += 1
        return (
            [{"name": f"S{chat_calls['n']}", "points": 1, "detail": "d"}],
            [],
            LlmResult(
                content="{}",
                usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            ),
            SimpleNamespace(
                messages=[],
                key="k",
                version="v",
                prompt_hash="h",
                input_chars=1,
                max_tokens=100,
                temperature=0.2,
                context_truncated=False,
                industry_profile_version=None,
            ),
            "pass",
        )

    monkeypatch.setattr(enrich_mod, "_invoke_score_chunk", fake_invoke)

    monkeypatch.setattr(chunks_mod, "_invoke_score_chunk", fake_invoke)
    monkeypatch.setattr(enrich_mod, "_chat_extract_chunk", fake_chat_chunk)

    out = enrich_structure_with_llm_scores(
        db=SimpleNamespace(get=lambda *_a, **_k: None),  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 评分标准\n" + ("x" * 50),
        structure={"overview": {}, "scores": [], "veto": [], "quality": {}},
        quality_tier="quality",
        chunk_parallelism=1,
    )
    assert invoke_calls["n"] == 0
    assert chat_calls["n"] == 3
    assert out["quality"]["score_chunks_ok"] == 3
    get_settings.cache_clear()
