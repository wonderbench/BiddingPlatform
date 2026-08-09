"""Layer 2 — 保存输出回放（无网络）：DTO / finish_reason / Markdown 门禁。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domains.chapters.validators import validate_chapter_markdown
from app.domains.outline.llm_schemas import DirectionsLlmOutput, OutlineLlmOutput
from app.domains.parse.llm_schemas import OverviewLlmOutput, ScoreExtractLlmOutput
from app.domains.plan.validators import validate_plan_markdown
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.json_util import extract_and_validate_object, reject_if_finish_length

_FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _load_json(name: str) -> dict | list:
    return json.loads((_FIXTURES / name).read_text(encoding="utf-8"))


def test_directions_valid_and_invalid_fixtures() -> None:
    valid = _load_json("directions_valid.json")
    dto = DirectionsLlmOutput.model_validate(valid)
    dto.assert_matches_chapters(
        [("c1", "第一章 项目概况"), ("c2", "第二章 实施方案")]
    )
    with pytest.raises(ValidationError):
        DirectionsLlmOutput.model_validate(_load_json("directions_invalid.json"))


def test_outline_valid_illegal_parent_and_unknown_score_refs() -> None:
    ok = OutlineLlmOutput.model_validate(_load_json("outline_valid.json"))
    assert len(ok.nodes) == 2
    ok.assert_score_refs_allowlist({"s1", "s2"})

    with pytest.raises(ValidationError):
        OutlineLlmOutput.model_validate(_load_json("outline_illegal_parent.json"))

    unknown = _load_json("outline_unknown_score_refs.json")
    allowlist = set(unknown.pop("allowlist"))
    tree = OutlineLlmOutput.model_validate(unknown)
    with pytest.raises(ValueError, match="非法 score_refs"):
        tree.assert_score_refs_allowlist(allowlist)


def test_overview_and_score_dto_fixtures() -> None:
    OverviewLlmOutput.model_validate(_load_json("overview_valid.json"))
    with pytest.raises(ValidationError):
        OverviewLlmOutput.model_validate(_load_json("overview_invalid.json"))

    ScoreExtractLlmOutput.model_validate(_load_json("score_valid.json"))
    with pytest.raises(ValidationError):
        ScoreExtractLlmOutput.model_validate(_load_json("score_invalid.json"))


def test_truncated_json_rejected_by_extract_and_validate() -> None:
    raw = (_FIXTURES / "truncated.json.txt").read_text(encoding="utf-8")
    with pytest.raises(LlmError):
        extract_and_validate_object(raw, model=DirectionsLlmOutput, kind="编写方向")


def test_finish_reason_length_rejection() -> None:
    llm_out = LlmResult(
        content='{"items":[]}',
        usage=LlmUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        finish_reason="length",
    )
    with pytest.raises(LlmError, match="截断"):
        reject_if_finish_length(llm_out, kind="目录")

    plan_md = (
        "# 样例项目规划方案\n\n"
        "## 一、项目总体认知与响应\n内容\n"
        "## 二、总体实施或服务路径\n内容\n"
        "## 三、组织与职责\n内容\n"
    )
    plan_fail = validate_plan_markdown(plan_md, finish_reason="length", require_length=False)
    assert not plan_fail.ok

    chapter_fail = validate_chapter_markdown(
        "拟开展质量管理工作并留存记录。",
        title="质量",
        finish_reason="length",
    )
    assert chapter_fail.status == "failed"
    assert "finish_reason_length" in chapter_fail.flags


def test_chapter_markdown_fixture_matrix() -> None:
    cases = _load_json("chapter_markdown_cases.json")
    assert isinstance(cases, dict)

    length = cases["length_fail"]
    r = validate_chapter_markdown(
        length["content"],
        title=length["title"],
        hard_max_chars=length["hard_max_chars"],
    )
    assert r.status == length["expect_status"]
    for flag in length["expect_flags"]:
        assert flag in r.flags

    illegal = cases["illegal_table"]
    r2 = validate_chapter_markdown(
        illegal["content"],
        title=illegal["title"],
        allow_table=illegal["allow_table"],
    )
    assert illegal["expect_flag"] in r2.flags

    mermaid = cases["mermaid_reject"]
    r3 = validate_chapter_markdown(mermaid["content"], title=mermaid["title"])
    assert r3.status == mermaid["expect_status"]
    for flag in mermaid["expect_flags"]:
        assert flag in r3.flags

    placeholder = cases["placeholder_ok"]
    r4 = validate_chapter_markdown(
        placeholder["content"],
        title=placeholder["title"],
    )
    assert r4.ok is placeholder["expect_ok"]
    for flag in placeholder["expect_flags"]:
        assert flag in r4.flags
