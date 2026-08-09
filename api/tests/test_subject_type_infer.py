"""subject_type 多信号推断（无付费 LLM）。"""

from __future__ import annotations

from app.domains.parse.procurement_scope import (
    format_requirements_for_prompt,
    normalize_requirement_item,
)


def test_supervisor_title_prefers_services() -> None:
    item = normalize_requirement_item(
        {"title": "工程施工监理内容", "kind": "work_task"}
    )
    assert item is not None
    assert item["subject_type"] == "services"


def test_unit_signals_works_vs_goods() -> None:
    works = normalize_requirement_item(
        {"title": "路基开挖", "unit": "立方米", "kind": "scope_object"}
    )
    goods = normalize_requirement_item(
        {"title": "服务器设备", "unit": "台", "kind": "deliverable"}
    )
    assert works is not None and works["subject_type"] == "works"
    assert goods is not None and goods["subject_type"] == "goods"


def test_format_requirements_includes_subject_type_tag() -> None:
    text = format_requirements_for_prompt(
        {
            "summary": "范围摘要",
            "items": [
                {
                    "title": "现场巡检服务",
                    "subject_type": "services",
                    "category": "task",
                    "kind": "task",
                }
            ],
        },
        purpose="outline",
    )
    assert "[工作任务/services]" in text
