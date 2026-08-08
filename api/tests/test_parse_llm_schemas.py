"""切片 C：解析 DTO / extract_and_validate_object / finish_reason 门禁。"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.domains.parse.llm_schemas import (
    OverviewLlmOutput,
    ScoreExtractLlmOutput,
    TechDirLlmOutput,
    TocFormatLlmOutput,
)
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.json_util import (
    extract_and_validate_object,
    extract_json_array,
    reject_if_finish_length,
)
from app.integrations.llm.prompts import CURRENT, get_prompt


def _valid_overview() -> dict:
    return {
        "summary_md": "# 项目概况\n\n" + ("基本信息与服务范围说明。" * 8),
        "facts": {
            "project_name": "示例项目",
            "project_no": None,
            "purchaser": None,
            "location": None,
            "lot": None,
            "scope": "养护",
            "scale": None,
            "duration": None,
            "budget": None,
            "standards": ["JTG"],
            "acceptance": [],
            "mandatory_constraints": [],
        },
        "missing_fields": ["budget"],
    }


def test_overview_dto_valid() -> None:
    dto = OverviewLlmOutput.model_validate(_valid_overview())
    assert dto.facts.project_name == "示例项目"
    assert "项目概况" in dto.summary_md


def test_overview_dto_rejects_extra_and_wrong_type() -> None:
    bad = _valid_overview()
    bad["extra_field"] = 1
    with pytest.raises(ValidationError):
        OverviewLlmOutput.model_validate(bad)

    bad2 = _valid_overview()
    bad2["facts"]["project_name"] = 123
    with pytest.raises(ValidationError):
        OverviewLlmOutput.model_validate(bad2)


def test_overview_dto_rejects_over_count_and_missing_h1() -> None:
    bad = _valid_overview()
    bad["facts"]["standards"] = [f"s{i}" for i in range(21)]
    with pytest.raises(ValidationError):
        OverviewLlmOutput.model_validate(bad)

    bad2 = _valid_overview()
    bad2["summary_md"] = "## 不是一级标题\n" + ("字" * 100)
    with pytest.raises(ValidationError):
        OverviewLlmOutput.model_validate(bad2)


def test_score_dto_rejects_confidence_out_of_range() -> None:
    with pytest.raises(ValidationError):
        ScoreExtractLlmOutput.model_validate(
            {
                "scores": [
                    {
                        "name": "项A",
                        "detail": "细则",
                        "confidence": 1.5,
                    }
                ],
                "veto": [],
            }
        )


def test_tech_dir_and_toc_level_rules() -> None:
    ok = TechDirLlmOutput.model_validate(
        {
            "tech_dir": [
                {"title": "总体方案", "level": 1, "evidence": "应包括"},
                {"title": "质量措施", "level": 2, "evidence": "应包括"},
            ]
        }
    )
    assert len(ok.tech_dir) == 2

    with pytest.raises(ValidationError):
        TechDirLlmOutput.model_validate(
            {
                "tech_dir": [
                    {"title": "A", "level": 1},
                    {"title": "B", "level": 3},
                ]
            }
        )

    with pytest.raises(ValidationError):
        TocFormatLlmOutput.model_validate(
            {"toc": [{"title": "小节", "level": 2}]}
        )


def test_extract_and_validate_object_happy_path() -> None:
    text = "前置说明\n```json\n" + json.dumps(_valid_overview(), ensure_ascii=False) + "\n```"
    dto = extract_and_validate_object(text, model=OverviewLlmOutput, kind="概况")
    assert isinstance(dto, OverviewLlmOutput)
    assert dto.facts.scope == "养护"


def test_extract_json_array_strict_rejects_non_object() -> None:
    raw = '[{"a":1}, "x"]'
    filtered = extract_json_array(raw, kind="测")
    assert filtered == [{"a": 1}]
    with pytest.raises(LlmError):
        extract_json_array(raw, kind="测", strict=True)


def test_reject_if_finish_length() -> None:
    ok = LlmResult(
        content="{}",
        usage=LlmUsage(0, 0, 0),
        finish_reason="stop",
    )
    reject_if_finish_length(ok, kind="测")
    bad = LlmResult(
        content="{",
        usage=LlmUsage(0, 0, 0),
        finish_reason="length",
    )
    with pytest.raises(LlmError) as exc:
        reject_if_finish_length(bad, kind="测")
    assert "截断" in exc.value.message


def test_parse_prompt_registry_current() -> None:
    assert CURRENT["parse.overview.extract"] == "v2"
    assert CURRENT["parse.overview.chunk"] == "v1"
    assert CURRENT["parse.overview.merge"] == "v2"
    assert CURRENT["parse.score.extract"] == "v2"
    assert CURRENT["parse.tech_dir.extract"] == "v2"
    assert CURRENT["parse.toc.format"] == "v2"
    assert CURRENT["common.json.syntax_repair"] == "v1"
    # 旧版仍可精确解析
    assert get_prompt("parse.overview.extract", "v1").version == "v1"
    assert get_prompt("parse.score.extract", "v1").version == "v1"
    v2 = get_prompt("parse.overview.extract")
    assert "事实整理助手" in v2.system_template
    assert "只依据输入数据抽取事实" in v2.system_template
    assert v2.temperature == 0.1
    assert v2.max_tokens_policy == "parse_overview_extract_2200"
    assert v2.industry_mode == "overview_focus"
