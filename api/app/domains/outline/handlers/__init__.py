"""目录 Job 处理器包：按 Job 类型分模块，对外保持 ``app.domains.outline.handlers`` 的原有名称。

模块划分：
- common：异常、检查点、取消/租约辅助
- drafts：方向 / 目录草稿结构与转换
- directions_llm：编写方向的 LLM 调用与校验
- directions：gen_outline_directions / gen_outline_direction_one
- chapter_preview：gen_outline_chapter_preview
- tree / tree_support：gen_outline
- pipeline：alloc_word_length / gen_outline_pipeline
"""

from __future__ import annotations

from app.domains.outline.handlers import (
    chapter_preview as _chapter_preview,
    common as _common,
    directions as _directions,
    directions_llm as _directions_llm,
    drafts as _drafts,
    pipeline as _pipeline,
    tree as _tree,
    tree_support as _tree_support,
)

_SUBMODULES = (
    _common,
    _drafts,
    _directions_llm,
    _directions,
    _chapter_preview,
    _tree,
    _tree_support,
    _pipeline,
)

# 旧单文件时代的名称（含下划线私有名与被测试 monkeypatch 的依赖名）继续可从包根导入
for _mod in _SUBMODULES:
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)

from app.domains.outline.handlers.common import OutlineJobError  # noqa: E402
from app.domains.outline.handlers.chapter_preview import handle_gen_outline_chapter_preview  # noqa: E402
from app.domains.outline.handlers.directions import (  # noqa: E402
    handle_gen_outline_direction_one,
    handle_gen_outline_directions,
)
from app.domains.outline.handlers.pipeline import (  # noqa: E402
    handle_alloc_word_length,
    handle_gen_outline_pipeline,
)
from app.domains.outline.handlers.tree import handle_gen_outline  # noqa: E402

__all__ = [
    "OutlineJobError",
    "handle_alloc_word_length",
    "handle_gen_outline",
    "handle_gen_outline_chapter_preview",
    "handle_gen_outline_direction_one",
    "handle_gen_outline_directions",
    "handle_gen_outline_pipeline",
]
