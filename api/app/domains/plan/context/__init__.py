"""规划上下文包：目录依据、硬事实、规划/目录/方向提示词与解析上下文装配。

模块划分：
- catalog_facts：目录依据、解析块与硬事实抽取
- parse_context：规划提示词与解析上下文装配
- outline_prompts：目录/方向/章预览提示词与目录风格偏好
"""

from __future__ import annotations

from app.domains.plan.context import (
    catalog_facts as _catalog_facts,
    outline_prompts as _outline_prompts,
    parse_context as _parse_context,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入
for _mod in (_catalog_facts, _parse_context, _outline_prompts):
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)
