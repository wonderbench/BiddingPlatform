"""将项目标题、目录顺序与章节 Markdown 组装为正式标书 DOCX。

模块划分：
- options：导出选项与版面常量
- primitives：字体、书签、域代码等底层 OOXML 辅助
- paragraphs / images / tables / headings / body：正文各类块的排版
- page：页面设置、页眉页脚、文档样式
- toc：目录与评分索引表
- builder：组装入口 ``build_project_docx`` / ``save_docx``
"""

from __future__ import annotations

from app.integrations.docx_export import (
    body as _body,
    builder as _builder,
    headings as _headings,
    images as _images,
    options as _options,
    page as _page,
    paragraphs as _paragraphs,
    primitives as _primitives,
    tables as _tables,
    toc as _toc,
)

_SUBMODULES = (
    _options,
    _primitives,
    _paragraphs,
    _images,
    _tables,
    _headings,
    _body,
    _page,
    _toc,
    _builder,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入
for _mod in _SUBMODULES:
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)

from app.integrations.docx_export.builder import build_project_docx, save_docx  # noqa: E402
from app.integrations.docx_export.options import DocxExportOptions, ImagePathResolver  # noqa: E402

__all__ = ["DocxExportOptions", "ImagePathResolver", "build_project_docx", "save_docx"]
