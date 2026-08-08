"""目录类 Prompt 规格。

切片 B：outline.generate v1 登记真实 system 文案（原 plan/context.outline_system_prompt），
保证 registry 与实发一致。directions / preview / ai_edit / word_length 留待切片 D。
"""

from __future__ import annotations

from app.integrations.llm.prompts.base import PromptSpec, RenderedPrompt, build_rendered_prompt

# 与历史 outline_system_prompt 的 base 段一致；{depth} 渲染时替换
_OUTLINE_GENERATE_V1_BASE = (
    "你是投标技术标目录专家。仅输出 JSON 数组，不要 Markdown 说明。"
    "每项字段：title（字符串）、level（1-{depth} 整数）、target_words（整数，可选）、"
    "score_refs（字符串数组，元素为招文「评分要点」列表中的 [id]）。"
    "层级用 level 表示，数组顺序即文档顺序。"
    "一级章标题用「一、」「二、」等中文序数前缀，标题须对应各评分章/依据章原文要点；"
    "二级用「（一）」「（二）」；三级及以下用「1.」「2.」或「1.1」等惯用编号。"
    "禁止把多个评分章合并进少数笼统大章；每一评分章/依据章必须各自作为一级节点充分展开。"
)

# 登记用代表性全文（score 模式、max_level=5），便于静态 hash / 评测
OUTLINE_GENERATE_V1_SYSTEM = (
    _OUTLINE_GENERATE_V1_BASE.format(depth=5)
    + "以评分项为骨架逐项成章并向下展开；每个叶子或相关节点应引用对应 score id；"
    "无法映射时可置 score_refs 为空数组。"
)

OUTLINE_GENERATE_V1 = PromptSpec(
    key="outline.generate",
    version="v1",
    description="方案目录 JSON 生成",
    system_template=OUTLINE_GENERATE_V1_SYSTEM,
    user_template="{{user_content}}",
    output_kind="json",
    temperature=0.4,
    max_tokens_policy="outline_default_8000",
    validator_name="OutlineLlmOutput",
    industry_mode="full",
)

SPECS: dict[tuple[str, str], PromptSpec] = {
    ("outline.generate", "v1"): OUTLINE_GENERATE_V1,
}

CURRENT: dict[str, str] = {
    "outline.generate": "v1",
}


def build_outline_system(basis_mode: str, *, max_level: int = 5) -> str:
    """目录生成 system：按依据模式切换骨架策略（与历史 outline_system_prompt 一致）。"""
    depth = max(3, min(6, int(max_level or 5)))
    base = _OUTLINE_GENERATE_V1_BASE.format(depth=depth)
    if basis_mode == "score":
        return (
            base
            + "以评分项为骨架逐项成章并向下展开；每个叶子或相关节点应引用对应 score id；"
            "无法映射时可置 score_refs 为空数组。"
        )
    if basis_mode == "tech_dir":
        hint = "以「目录依据」中的技术标目录模板要求为骨架展开"
    elif basis_mode == "existing":
        hint = "以「目录依据」中的已有目录为骨架展开（可微调层级，勿大幅改写章名）"
    elif basis_mode == "part":
        hint = "以「目录依据」中的分部分项目录草稿为骨架展开"
    else:
        hint = "以「目录依据」列表为骨架展开"
    return (
        base
        + f"{hint}；章节标题优先对齐目录依据条目。"
        "评分要点仅作响应映射：能对应则写入 score_refs，不能则空数组；"
        "不要抛开目录依据另起一套仅按评分项的目录。"
    )


def render_outline_generate(
    *,
    user_content: str,
    basis_mode: str,
    max_level: int = 5,
    temperature: float | None = None,
    max_tokens: int | None = None,
    industry_profile_version: str | None = None,
    industry_profile_label: str | None = None,
) -> RenderedPrompt:
    system = build_outline_system(basis_mode, max_level=max_level)
    return build_rendered_prompt(
        OUTLINE_GENERATE_V1,
        system_content=system,
        user_content=user_content,
        temperature=temperature,
        max_tokens=max_tokens,
        industry_profile_version=industry_profile_version,
        industry_profile_label=industry_profile_label,
    )
