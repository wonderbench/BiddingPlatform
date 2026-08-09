"""规划 PlanSection 解析与确定性 Markdown 渲染（无付费 LLM）。"""

from __future__ import annotations

import pytest

from app.domains.plan.sections import parse_plan_sections, render_plan_sections_md
from app.domains.plan.validators import validate_plan_markdown
from app.integrations.llm.base import LlmError


def test_parse_and_render_plan_sections_roundtrip() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": "本方案响应项目范围与期限。", "target_chars": 700},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "分阶段推进巡检与处置。", "target_chars": 600},
        {"key": "org", "title": "三、组织与职责", "body": "项目经理统筹现场班组。", "target_chars": 500},
        {"key": "catalog_quality", "title": "四、质量与验收控制", "body": "按招文标准组织验收。"}
      ]
    }"""
    sections = parse_plan_sections(raw)
    assert [s.key for s in sections] == ["overall", "path", "org", "catalog_quality"]
    assert sections[0].target_chars == 700

    md = render_plan_sections_md(sections, project_title="样例养护工程")
    assert md.startswith("# 样例养护工程项目规划方案\n")
    assert "## 一、项目总体认知与响应" in md
    assert "## 二、总体实施或服务路径" in md
    assert "## 三、组织与职责" in md
    assert "## 四、质量与验收控制" in md
    assert "本方案响应项目范围与期限。" in md

    validation = validate_plan_markdown(md, require_length=False)
    assert validation.ok, validation.errors


def test_parse_plan_sections_rejects_empty_canonical_body() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": ""},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "有正文"},
        {"key": "org", "title": "三、组织与职责", "body": "有正文"}
      ]
    }"""
    with pytest.raises(LlmError, match="overall 正文为空"):
        parse_plan_sections(raw)


def test_parse_plan_sections_rejects_duplicate_keys() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": "认知"},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "路径"},
        {"key": "org", "title": "三、组织与职责", "body": "组织"},
        {"key": "path", "title": "二、重复路径", "body": "重复"}
      ]
    }"""
    with pytest.raises(LlmError, match="key 不得重复"):
        parse_plan_sections(raw)
