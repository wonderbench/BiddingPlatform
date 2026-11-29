"""工程标章节上下文包：角色 / 工作对象 / 规划节匹配 / 按章装配。

仅面向工程招投标（施工/养护/监理/检测/设计/咨询），不引入货物商贸路径。

模块划分：
- text：共用文本与 JSON 小工具
- roles：项目角色与工作对象推断
- matching：规划节匹配与评分/需求/证据片段筛选
- assembly：章级查询键与上下文包装配
"""

from __future__ import annotations

from app.domains.plan.chapter_context import (
    assembly as _assembly,
    matching as _matching,
    roles as _roles,
    text as _text,
)

# 旧单文件时代的名称（含下划线私有名）继续可从包根导入
for _mod in (_text, _roles, _matching, _assembly):
    for _name, _value in vars(_mod).items():
        if not _name.startswith("__"):
            globals().setdefault(_name, _value)

__all__ = [
    "PROJECT_ROLES",
    "WORK_OBJECTS",
    "ChapterQuery",
    "assemble_chapter_context",
    "build_chapter_context_pack",
    "extract_plan_sections",
    "format_chapter_context_compact",
    "infer_project_role",
    "infer_work_object",
    "match_plan_section",
    "role_from_project_biz",
]
