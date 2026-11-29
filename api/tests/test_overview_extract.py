"""概况 LLM 整理：quality 多窗、light 跳过、失败回退（mock，不实调）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.domains.parse.overview_extract import (
    _iter_overview_chunks,
    _overview_region_text,
    enrich_structure_with_llm_overview,
)
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from tests.fixtures.samples import HUANGDAI_MD

_SUMMARY_MD = (
    "# 项目概况\n\n"
    "## 一、基本信息\n\n"
    "项目名称：黄埭镇道路养护服务项目。采购编号 XZ001。采购单位为相城区相关单位。\n\n"
    "## 二、工作范围与目标\n\n"
    "道路养护、标志维修、日常巡视等服务内容。\n\n"
    "## 三、关键技术或服务要求\n\n"
    "按招文技术规范执行质量与安全要求。\n\n"
    "## 四、履约与验收约束\n\n"
    "按合同约定期限履约并验收。"
)

_FACTS_JSON = json.dumps(
    {
        "facts": {
            "project_name": "黄埭镇道路养护服务项目",
            "project_no": "XZ001",
            "purchaser": None,
            "location": None,
            "lot": None,
            "scope": "道路养护",
            "scale": None,
            "duration": None,
            "budget": None,
            "standards": [],
            "acceptance": [],
            "mandatory_constraints": [],
        },
        "missing_fields": ["budget"],
    },
    ensure_ascii=False,
)

_SUMMARY_JSON = json.dumps({"summary_md": _SUMMARY_MD}, ensure_ascii=False)

_LLM_JSON = json.dumps(
    {
        "summary_md": _SUMMARY_MD,
        "facts": {
            "project_name": "黄埭镇道路养护服务项目",
            "project_no": "XZ001",
            "purchaser": None,
            "location": None,
            "lot": None,
            "scope": "道路养护",
            "scale": None,
            "duration": None,
            "budget": None,
            "standards": [],
            "acceptance": [],
            "mandatory_constraints": [],
        },
        "missing_fields": ["budget"],
    },
    ensure_ascii=False,
)

_CHUNK_JSON = json.dumps(
    {
        "facts": [
            {
                "field": "scope",
                "value": "道路养护服务范围",
                "evidence": "服务范围含道路养护",
            }
        ],
        "requirements": ["巡视要求与工期约束"],
        "standards": [],
    },
    ensure_ascii=False,
)


def _patch_llm_ok(monkeypatch) -> None:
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
            protocol="openai",
            model_ref="p:m",
        ),
    )
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.record_usage",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "app.domains.parse.overview_extract.record_parse_usage",
        lambda *_a, **_k: None,
    )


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
    _patch_llm_ok(monkeypatch)
    calls = {"n": 0}

    def fake_chat(**_kwargs: object) -> LlmResult:
        calls["n"] += 1
        body = _FACTS_JSON if calls["n"] == 1 else _SUMMARY_JSON
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=3, completion_tokens=8, total_tokens=11),
            finish_reason="stop",
        )

    monkeypatch.setattr("app.domains.parse.llm_call.openai_compat.chat", fake_chat)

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
    assert calls["n"] == 2
    assert out["overview"]["summary_source"] == "llm"
    assert "项目概况" in out["overview"]["summary"]
    assert out["overview"]["facts"]["project_name"] == "黄埭镇道路养护服务项目"
    assert out["overview"]["facts"]["scope"] == "道路养护"
    assert out["quality"]["overview_extract"] == "llm"
    assert out["quality"]["overview_model"] == "deepseek-v4-flash"
    assert out["quality"]["overview_pack_chars"] > 0


def test_quality_keeps_heuristic_on_llm_failure(monkeypatch) -> None:
    _patch_llm_ok(monkeypatch)

    def fail_chat(**_kwargs: object) -> LlmResult:
        raise LlmError("mock fail")

    monkeypatch.setattr("app.domains.parse.llm_call.openai_compat.chat", fail_chat)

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


def test_finish_reason_length_keeps_heuristic(monkeypatch) -> None:
    _patch_llm_ok(monkeypatch)

    def truncated_chat(**_kwargs: object) -> LlmResult:
        return LlmResult(
            content=_FACTS_JSON[:40],
            usage=LlmUsage(prompt_tokens=1, completion_tokens=2, total_tokens=3),
            finish_reason="length",
        )

    monkeypatch.setattr("app.domains.parse.llm_call.openai_compat.chat", truncated_chat)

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


def test_facts_kept_when_summary_fails(monkeypatch) -> None:
    """P2：正文失败时 facts 仍保留。"""
    _patch_llm_ok(monkeypatch)
    calls = {"n": 0}

    def fake_chat(**_kwargs: object) -> LlmResult:
        calls["n"] += 1
        if calls["n"] == 1:
            return LlmResult(
                content=_FACTS_JSON,
                usage=LlmUsage(prompt_tokens=2, completion_tokens=4, total_tokens=6),
                finish_reason="stop",
            )
        raise LlmError("summary fail")

    monkeypatch.setattr("app.domains.parse.llm_call.openai_compat.chat", fake_chat)
    db = SimpleNamespace(get=lambda *_a, **_k: None)
    out = enrich_structure_with_llm_overview(
        db=db,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 项目概况\n" + ("内容" * 40),
        structure={"overview": {"title": "黄埭", "summary": "启发式"}, "quality": {}},
        quality_tier="quality",
    )
    assert out["overview"]["facts"]["project_no"] == "XZ001"
    assert out["overview"]["summary"] == "启发式"
    assert out["quality"]["overview_extract"] == "facts_only"


def test_overview_region_prefers_atx_chapter_over_cover() -> None:
    md = """**苏州市相城区政府采购**

封面与目录：

- 第四章招标书

# 第一章投标邀请函

邀请函正文。

# **第四章招标书**

项目名称：黄埭镇道路养护。

服务范围：道路养护与巡视。

# **第五章合同主要条款**

合同条款。

# **第六章评分标准**

评分项。

**附件1：清单及单价最高限价**

标志板维修 46 块
"""
    region = _overview_region_text(md)
    assert "第四章招标书" in region
    assert "黄埭镇道路养护" in region
    assert "苏州市相城区政府采购" not in region
    assert "标志板维修" not in region
    assert "# **第五章合同主要条款**" not in region
    assert "第六章评分标准" not in region


def test_quality_dual_call_facts_then_summary(monkeypatch) -> None:
    """多区域事实 + 正文两次调用（替代旧 chunk/merge 路径）。"""
    calls = {"n": 0}
    _patch_llm_ok(monkeypatch)

    def fake_chat(**_kwargs: object) -> LlmResult:
        calls["n"] += 1
        body = _FACTS_JSON if calls["n"] == 1 else _SUMMARY_JSON
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=2, completion_tokens=4, total_tokens=6),
            finish_reason="stop",
        )

    monkeypatch.setattr("app.domains.parse.llm_call.openai_compat.chat", fake_chat)

    db = SimpleNamespace(get=lambda *_a, **_k: None)
    out = enrich_structure_with_llm_overview(
        db=db,  # type: ignore[arg-type]
        user_id="u1",
        markdown_text="# 第四章招标书\n" + ("内容" * 50),
        structure={"overview": {"title": "黄埭", "summary": "旧"}, "quality": {}},
        quality_tier="quality",
        project_id="p1",
        job_id="j1",
    )
    assert calls["n"] == 2
    assert out["overview"]["summary_source"] == "llm"
    assert out["quality"]["overview_extract"] == "llm"
    assert "项目概况" in out["overview"]["summary"]
    assert out["overview"]["facts"]["project_no"] == "XZ001"


def test_iter_overview_chunks_splits_long_region() -> None:
    body = "概况HEAD\n" + ("正文段落。" * 2000) + "\n概况TAIL"
    chunks = _iter_overview_chunks(body, limit=800, overlap=100, max_chunks=8)
    assert len(chunks) >= 2
    assert "概况HEAD" in chunks[0]
    assert "概况TAIL" in chunks[-1]


def test_real_md_overview_region_hits_chapter4() -> None:
    text = HUANGDAI_MD
    region = _overview_region_text(text)
    assert "第四章招标书" in region
    assert "苏州市相城区政府采购" not in region
    assert "标志板维修" not in region
    assert "附件1：2026年黄埭镇道路养护" not in region
    assert "# **第五章合同主要条款**" not in region
    assert len(region) > 500
    print(f"overview_region_chars={len(region)}")
