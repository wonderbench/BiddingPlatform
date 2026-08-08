"""解析类 Prompt 规格占位——切片 C 再登记 overview/score/tech_dir/toc。"""

from __future__ import annotations

from app.integrations.llm.prompts.base import PromptSpec

# 切片 C 填充；CURRENT 空映射表示解析域尚未切换 registry
SPECS: dict[tuple[str, str], PromptSpec] = {}

CURRENT: dict[str, str] = {}
