"""章节 Job 处理器包：按关注点分模块，对外保持 ``app.domains.chapters.handlers`` 的原有名称。

模块划分：
- common：异常、取消检测、节点标题、并行度
- context：写作规划切片、一级方向、评分项与写作元信息提示段
- knowledge_evidence：知识库命中与证据落库
- quality：质量标记、Markdown 修复、字数统计
- prepare：单章撰写前置准备（模型解析与 Prompt 组装）
- generate：单章 LLM 调用、流式落库与结果收尾
- write_chapters / rewrite_chapter：两类 Job 处理器
"""

from __future__ import annotations

from app.domains.chapters.handlers import (
    common as _common,
    context as _context,
    generate as _generate,
    knowledge_evidence as _knowledge_evidence,
    prepare as _prepare,
    quality as _quality,
    rewrite_chapter as _rewrite_chapter,
    write_chapters as _write_chapters,
)

_SUBMODULES = (
    _common,
    _context,
    _knowledge_evidence,
    _quality,
    _prepare,
    _generate,
    _write_chapters,
    _rewrite_chapter,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入；
# 被 monkeypatch 的依赖名（如 resolve_llm_for_user）须在实际查找它的子模块上打补丁
for _mod in _SUBMODULES:
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)

from app.domains.chapters.handlers.common import ChapterJobError  # noqa: E402
from app.domains.chapters.handlers.rewrite_chapter import handle_rewrite_chapter  # noqa: E402
from app.domains.chapters.handlers.write_chapters import handle_write_chapters  # noqa: E402

__all__ = ["ChapterJobError", "handle_rewrite_chapter", "handle_write_chapters"]
