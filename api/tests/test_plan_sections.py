"""规划 PlanSection 解析与确定性 Markdown 渲染（无付费 LLM）。"""

from __future__ import annotations

import pytest

from app.domains.plan.sections import (
    parse_plan_sections,
    render_plan_sections_md,
)
from app.domains.plan.validators import validate_plan_markdown
from app.integrations.llm.base import LlmError


def _pad_body(prefix: str, min_len: int) -> str:
    s = prefix
    while len(s) < min_len:
        s += "。本方案按招文要求组织响应。"
    return s[:min_len]


def test_parse_and_render_plan_sections_roundtrip() -> None:
    # target 合计 2200 → 渲染允许 1870–2530
    body_len = 480
    raw = f"""{{
      "sections": [
        {{"key": "overall", "title": "一、项目总体认知与响应", "body": "{_pad_body('本方案响应项目范围与期限。', body_len)}", "target_chars": 700}},
        {{"key": "path", "title": "二、总体实施或服务路径", "body": "{_pad_body('分阶段推进巡检与处置。', body_len)}", "target_chars": 600}},
        {{"key": "org", "title": "三、组织与职责", "body": "{_pad_body('项目经理统筹现场班组。', body_len)}", "target_chars": 500}},
        {{"key": "catalog_quality", "title": "四、质量与验收控制", "body": "{_pad_body('按招文标准组织验收。', body_len)}", "target_chars": 400}}
      ]
    }}"""
    sections = parse_plan_sections(raw)
    assert [s.key for s in sections] == ["overall", "path", "org", "catalog_quality"]
    # 解析后按实际 body 校正 target_chars（申报 2200 仅作额度合同校验）
    assert sections[0].target_chars == body_len
    assert sum(s.target_chars for s in sections) == body_len * 4

    md = render_plan_sections_md(sections, project_title="样例养护工程")
    assert md.startswith("# 样例养护工程项目规划方案\n")
    assert "## 一、项目总体认知与响应" in md
    assert "## 二、总体实施或服务路径" in md
    assert "## 三、组织与职责" in md
    assert "## 四、质量与验收控制" in md
    n = len(md.strip())
    target_sum = body_len * 4
    assert int(target_sum * 0.85) <= n <= int(target_sum * 1.15)

    validation = validate_plan_markdown(md, require_length=False)
    assert validation.ok, validation.errors


def test_parse_plan_sections_requires_target_chars() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": "有正文", "target_chars": 700},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "有正文", "target_chars": 600},
        {"key": "org", "title": "三、组织与职责", "body": "有正文"}
      ]
    }"""
    with pytest.raises(LlmError, match="缺少 target_chars"):
        parse_plan_sections(raw)


def test_parse_plan_sections_rejects_empty_canonical_body() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": "", "target_chars": 700},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "有正文", "target_chars": 600},
        {"key": "org", "title": "三、组织与职责", "body": "有正文", "target_chars": 500}
      ]
    }"""
    with pytest.raises(LlmError, match="规划章节第 1 项无效"):
        parse_plan_sections(raw)


def test_parse_plan_sections_rejects_empty_extra_section_body() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": "有正文", "target_chars": 700},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "有正文", "target_chars": 600},
        {"key": "org", "title": "三、组织与职责", "body": "有正文", "target_chars": 500},
        {"key": "catalog_quality", "title": "四、质量与验收控制", "body": "", "target_chars": 400}
      ]
    }"""
    with pytest.raises(LlmError, match="规划章节第 4 项无效"):
        parse_plan_sections(raw)


def test_parse_plan_sections_reconciles_optimistic_targets() -> None:
    """申报 target 偏高、正文偏短（宁短勿注水）时，校正后仍可渲染发布。"""
    bodies = [
        _pad_body("本方案响应江苏省普通国省道安全监督检查范围与期限。", 371),
        _pad_body("分两轮监督检查推进现场核查与问题闭环。", 336),
        _pad_body("项目负责人统筹各组检查与报告编制。", 247),
        _pad_body("对照招文目录组织安全生产形势研判。", 251),
        _pad_body("按节点编制工作组织与进度计划。", 219),
        _pad_body("识别重点难点并给出对策措施。", 224),
        _pad_body("明确服务目标与保障措施。", 214),
    ]
    # 申报合计 2700（合同内），正文合计约 1862
    declared = [500, 450, 350, 350, 350, 350, 350]
    titles = [
        "一、项目总体认知与响应",
        "二、总体实施或服务路径",
        "三、组织与职责",
        "四、对我省普通公路安全生产形势以及安全检查重点的理解",
        "五、对项目实施的工作组织和进度计划方案",
        "六、对本项目实施的重点和难点分析及对策措施",
        "七、服务的目标及保障措施",
    ]
    keys = [
        "overall",
        "path",
        "org",
        "catalog_understanding",
        "catalog_org_plan",
        "catalog_difficulty",
        "catalog_service",
    ]
    items = []
    for key, title, body, tc in zip(keys, titles, bodies, declared, strict=True):
        items.append(
            f'{{"key": "{key}", "title": "{title}", "body": "{body}", "target_chars": {tc}}}'
        )
    raw = '{"sections": [' + ", ".join(items) + "]}"
    sections = parse_plan_sections(raw)
    assert sum(s.target_chars for s in sections) == sum(len(b) for b in bodies)
    md = render_plan_sections_md(
        sections,
        project_title="2026年江苏省普通国省道基础设施安全第三方监督检查项目",
    )
    assert "## 一、项目总体认知与响应" in md
    assert "监督检查" in md


def test_parse_plan_sections_rejects_duplicate_keys() -> None:
    raw = """{
      "sections": [
        {"key": "overall", "title": "一、项目总体认知与响应", "body": "认知", "target_chars": 700},
        {"key": "path", "title": "二、总体实施或服务路径", "body": "路径", "target_chars": 600},
        {"key": "org", "title": "三、组织与职责", "body": "组织", "target_chars": 500},
        {"key": "path", "title": "二、重复路径", "body": "重复", "target_chars": 400}
      ]
    }"""
    with pytest.raises(LlmError, match="key 不得重复"):
        parse_plan_sections(raw)
