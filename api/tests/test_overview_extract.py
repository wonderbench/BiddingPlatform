"""概况 LLM 整理：quality 调用、light 跳过、失败回退（mock，不实调）。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.parse.overview_extract import enrich_structure_with_llm_overview
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage


def test_light_tier_skips_overview_llm(monkeypatch) -> None:
    called = {"n": 0}

    def _boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("light 不应调 LLM")

    monkeypatch.setattr(
        "app.domains.parse.overview_extract.resolve_llm_for_user",
        _boom,
    )
    structure = {
        "overview": {"title": "测", "summary": "启发式概况"},
        "quality": {},
    }
    out = enrich_structure_with_llm_overview(
        db=None,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 招文\n项目概况",
        structure=structure,
        quality_tier="light",
    )
    assert called["n"] == 0
    assert out["overview"]["summary"] == "启发式概况"
    assert out["quality"]["overview_extract"] == "skipped_light"


def test_quality_replaces_summary_on_success(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.SettingsAiRepository",
        lambda _db: SimpleNamespace(get_defaults=lambda _uid: None),
    )
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_id="deepseek-v4-flash",
            base_url="https://example.test",
            api_key="sk-x",
            model_ref="p:m",
        ),
    )

    llm_body = (
        "# 工程概况\n\n"
        "## 一、项目概况\n\n"
        "项目名称：黄埭镇道路养护服务项目。采购编号 XZ001。\n\n"
        "## 二、工程（或服务）范围\n\n"
        "道路养护、标志维修等。\n\n"
        "## 三、技术与质量要求\n\n"
        "按招文技术规范执行。\n\n"
        "## 四、其他要求\n\n"
        "无。"
    )

    def fake_chat(**_kwargs: object) -> LlmResult:
        return LlmResult(
            content=llm_body,
            usage=LlmUsage(prompt_tokens=3, completion_tokens=8, total_tokens=11),
        )

    monkeypatch.setattr("app.domains.parse.overview_extract.openai_compat.chat", fake_chat)
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.record_usage",
        lambda *_a, **_k: None,
    )

    db = SimpleNamespace(get=lambda *_a, **_k: None)
    structure = {
        "overview": {"title": "黄埭", "summary": "封面堆叠原文"},
        "quality": {},
    }
    out = enrich_structure_with_llm_overview(
        db=db,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 项目概况\n" + ("内容" * 40),
        structure=structure,
        quality_tier="quality",
        project_id="p1",
        job_id="j1",
    )
    assert out["overview"]["summary_source"] == "llm"
    assert "工程概况" in out["overview"]["summary"]
    assert out["quality"]["overview_extract"] == "llm"
    assert out["quality"]["overview_model"] == "deepseek-v4-flash"


def test_quality_keeps_heuristic_on_llm_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.SettingsAiRepository",
        lambda _db: SimpleNamespace(get_defaults=lambda _uid: None),
    )
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_id="deepseek-v4-flash",
            base_url="https://example.test",
            api_key="sk-x",
            model_ref="p:m",
        ),
    )

    def fail_chat(**_kwargs: object) -> LlmResult:
        raise LlmError("mock fail")

    monkeypatch.setattr("app.domains.parse.overview_extract.openai_compat.chat", fail_chat)
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.record_usage",
        lambda *_a, **_k: None,
    )

    db = SimpleNamespace(get=lambda *_a, **_k: None)
    structure = {
        "overview": {"title": "黄埭", "summary": "启发式保留"},
        "quality": {},
    }
    out = enrich_structure_with_llm_overview(
        db=db,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 项目概况\n" + ("内容" * 40),
        structure=structure,
        quality_tier="quality",
    )
    assert out["overview"]["summary"] == "启发式保留"
    assert out["overview"].get("summary_source") is None
