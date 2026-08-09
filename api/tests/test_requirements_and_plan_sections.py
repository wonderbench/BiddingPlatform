"""采购需求 Prompt 装配（无付费 API）。"""

from __future__ import annotations

from app.domains.parse.procurement_scope import (
    extract_procurement_scope,
    format_requirements_for_prompt,
)
from tests.fixtures.parse_snippets import PROCUREMENT_MD


def test_format_requirements_includes_non_work_task() -> None:
    scope = extract_procurement_scope(PROCUREMENT_MD)
    text = format_requirements_for_prompt(scope, purpose="plan", limit=36)
    assert "工作任务" in text or "成果物" in text
    assert "[" in text
    assert "范围摘要" in text or "检查井" in text or "开工" in text
