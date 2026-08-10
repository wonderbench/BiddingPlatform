"""目录类 Prompt 规格：generate v1 保留；CURRENT 切到 directions/generate/preview/word_length v2。"""

from __future__ import annotations

from app.integrations.llm.prompts.base import (
    COMMON_EXTRACT_GUARD,
    PromptSpec,
    PromptVersionUnavailableError,
    RenderedPrompt,
    build_rendered_prompt,
    fill_common_system_guard,
    wrap_user_requirements,
)
from app.integrations.llm.prompts.fence import fence_untrusted
from app.integrations.llm.prompts.industry import (
    format_industry_profile_text,
    get_industry_profile,
    industry_profile_label,
)

# ─── outline.generate v1（历史，按 level 扁平数组）───

_OUTLINE_GENERATE_V1_BASE = (
    "你是投标技术标目录专家。仅输出 JSON 数组，不要 Markdown 说明。"
    "每项字段：title（字符串）、level（1-{depth} 整数）、target_words（整数，可选）、"
    "score_refs（字符串数组，元素为招文「评分要点」列表中的 [id]）。"
    "层级用 level 表示，数组顺序即文档顺序。"
    "一级章标题用「一、」「二、」等中文序数前缀，标题须对应各评分章/依据章原文要点；"
    "二级用「（一）」「（二）」；三级及以下用「1.」「2.」或「1.1」等惯用编号。"
    "禁止把多个评分章合并进少数笼统大章；每一评分章/依据章必须各自作为一级节点充分展开。"
)

OUTLINE_GENERATE_V1_SYSTEM = (
    _OUTLINE_GENERATE_V1_BASE.format(depth=5)
    + "以评分项为骨架逐项成章并向下展开；每个叶子或相关节点应引用对应 score id；"
    "无法映射时可置 score_refs 为空数组。"
)

OUTLINE_GENERATE_V1 = PromptSpec(
    key="outline.generate",
    version="v1",
    description="方案目录 JSON 生成（历史数组）",
    system_template=OUTLINE_GENERATE_V1_SYSTEM,
    user_template="{{user_content}}",
    output_kind="json",
    temperature=0.4,
    max_tokens_policy="outline_default_8000",
    validator_name="OutlineLlmOutput",
    industry_mode="full",
)

# ─── §6.7 outline.directions v2 ───

_DIRECTIONS_V2_BODY = """你是投标技术方案编写方向策划助手。编写方向是“本章应写什么、按什么顺序写、如何形成可核验闭环”的简短议程，不是最终正文，也不是目录树。

只输出 JSON 对象。items 数量、顺序和 chapter_key 必须与输入章节完全一致（原样回传服务端 key，禁止自造）：

{
  "items": [
    {
      "chapter_key": "输入chapter_key",
      "title": "输入章名原文",
      "content": "1. 主题块\\n(1) 可执行要点\\n(2) 可执行要点\\n2. 下一主题块\\n(1) ...\\n(2) ..."
    }
  ]
}

每章 content 要求：
1. 不少于 {{direction_chars_min}} 个中文字符，宜写满至约 {{direction_chars_max}}；明显短于下限视为不合格，禁止写成二三百字的摘要；
2. {{theme_blocks_min}}–{{theme_blocks_max}} 个“1. 2.”主题块；关键点/风险类且下限≥900 时，每块至少 3–4 条独立换行的“(1)(2)”要点；总体方案类每块 1–2 条即可；其余每块至少 2 条；
3. 输入中的采购范围/工作项清单：能对应的每项至少写一条要点；无法对应的列在末尾一句说明，不得假装覆盖；
4. 关键点、风险类章节的要点尽量按「部位或工序 → 风险机理或技术难点 → 后果 → 监理/实施动作与核验证据」展开；禁止「加强检查」「及时纠偏」「按合同程序执行」等可套用于任意项目的句子单独成条；
5. 总体方案类章节以铺开维度为主，优先 6–8 个主题块（如目标范围、工作流程、机构设置、人员计划、岗位职责、工作方法、保证措施、制度、成果物），每块要点可精简至 1–2 条，维度勿重复；
6. 「建设分析理解」类背景主题块最多一句，且须落到具体路段/对象、作业环境或工期气候匹配，不写通用项目概况；
7. 体现当前行业角色和专业侧重点，但不得加入招文没有的参数、频次或承诺；
8. 不写完整正文；不得将多个编号挤在同一行。"""

_DIRECTIONS_V2_USER = """请为以下章节生成编写方向。

章节、ID及相关评分点：
{{chapters_payload_fenced}}

相关规划摘录：
{{plan_excerpt_fenced}}

项目硬事实与本批相关招文：
{{relevant_context_fenced}}

{{user_requirements_block}}"""

OUTLINE_DIRECTIONS_V2 = PromptSpec(
    key="outline.directions",
    version="v2",
    description="章级编写方向批量生成",
    system_template="{{common_system_guard}}\n\n" + _DIRECTIONS_V2_BODY,
    user_template=_DIRECTIONS_V2_USER,
    output_kind="json",
    temperature=0.2,
    max_tokens_policy="outline_directions_3600",
    validator_name="DirectionsLlmOutput",
    industry_mode="full",
)

# ─── §6.8 outline.generate / preview v2 ───

_OUTLINE_GENERATE_V2_BODY = """你是投标技术文件目录策划助手。任务是把已确认的目录依据、编写方向和评分映射组织成可直接撰写的目录树。

本任务中：章级编写方向为服务端已确认的本章展开依据，不是普通参考资料；「采购需求/服务内容」清单条目视为已确认项目事实，可直接用于命名节点。

只输出 JSON 对象，不要 Markdown 或解释：

{
  "nodes": [
    {
      "node_key": "本次响应内唯一临时键",
      "parent_key": null,
      "title": "章节标题",
      "level": 1,
      "chapter_key": "一级章必须原样回传服务端chapter_key",
      "score_refs": ["输入中存在的评分项ID"]
    }
  ]
}

规则：
1. nodes 顺序就是文档先序顺序；node_key 唯一，parent_key 只能指向此前已经出现的节点；
2. 一级节点必须覆盖输入依据章，不得把多个依据章合并成一个笼统章节；
3. 每个一级节点必须带 chapter_key，且与输入编写方向的 chapter_key 一一对应、禁止自造或调换；子节点不要带 chapter_key；
4. basis_mode=score 时以评分主题为一级骨架；其他模式保持目录依据的主要章名和顺序；
5. 行业画像仅提供术语与角色边界；下级节点内容优先取自编写方向与采购清单，二者无可用内容时才按行业通用维度补位，不得用画像替代方向或清单已有的具体条目；
6. 二级及以下节点必须优先从该章编写方向的主题块与要点派生；方向中点名的部位、工序、材料、作业场景应各自实例化为节点标题（如「伸缩缝维修关键控制」）；方向已有具体条目时禁止用「XX分析／XX识别与评估／XX策略」类抽象拆分替代；
7. 关键点、风险、质量类章节应按采购清单条目逐项实例化下级节点；清单有条目时不得只用抽象管理维度凑数；
8. 层级目标为 {{target_depth}} 级，但不为凑层级制造同义节点；
9. 总节点控制在 {{node_count_min}}–{{node_count_max}} 个；
10. 标题宜为 4–28 个中文字符的短语，不写完整论述句；同级标题不得重复或只替换“管理、措施、保障”等近义词；
11. score_refs 只能使用输入提供的评分项 ID；无法对应时返回空数组；
12. 不输出 target_words，篇幅由后续独立环节分配。"""

_OUTLINE_GENERATE_V2_USER = """请生成目录树。

生成范围：{{scope_mode}}
目录依据模式：{{basis_mode}}
目录风格：{{catalog_style}}
目标层级：{{target_depth}}
节点预算：{{node_count_min}}–{{node_count_max}}

目录依据：
{{catalog_basis_fenced}}

章级编写方向：
{{directions_fenced}}

规划摘要：
{{plan_excerpt_fenced}}

评分项短索引：
{{score_catalog_fenced}}

项目硬事实：
{{hard_facts_fenced}}

{{user_requirements_block}}"""

OUTLINE_GENERATE_V2 = PromptSpec(
    key="outline.generate",
    version="v2",
    description="方案目录树（node_key/parent_key）",
    system_template="{{common_system_guard}}\n\n" + _OUTLINE_GENERATE_V2_BODY,
    user_template=_OUTLINE_GENERATE_V2_USER,
    output_kind="json",
    # 纯结构任务：降采样方差，避免「重新生成」无意义抖动
    temperature=0.0,
    max_tokens_policy="outline_generate_dynamic",
    validator_name="OutlineLlmOutput",
    industry_mode="full",
)

OUTLINE_PREVIEW_V2 = PromptSpec(
    key="outline.preview",
    version="v2",
    description="单章目录预览（复用 generate 模板；节点预算与分批同源）",
    system_template="{{common_system_guard}}\n\n" + _OUTLINE_GENERATE_V2_BODY,
    user_template=_OUTLINE_GENERATE_V2_USER,
    output_kind="json",
    temperature=0.0,
    max_tokens_policy="outline_preview_dynamic",
    validator_name="OutlineLlmOutput",
    industry_mode="full",
)

# ─── §6.9 outline.word_length v2 ───

_WORD_LENGTH_V2_BODY = """你是投标技术方案篇幅分配助手。当前行业复杂度提示只用于判断内容复杂度，不是项目事实：
{{complexity_hint}}

只输出 JSON 对象：
{
  "items": [
    {"node_id": "输入ID", "gear": 1200, "basis": "不超过40字的依据"}
  ]
}

要求：
1. 每个输入叶子恰好返回一次，顺序一致；
2. gear 只能从 {{allowed_gears}} 中选择；
3. 综合评分权重、技术复杂度、内容独立性、表格需求和证据链长度；
4. 默认优先 900–3,600 字；叶子节点档位以 3,600 为上限，更大篇幅需求通过目录细化拆分子节点解决，不产生单叶超长目标；
5. 不得仅因标题较长或行业名称听起来复杂就增加篇幅；
6. basis 只说明主要原因，不写正文。"""

_WORD_LENGTH_V2_USER = """可选篇幅档位：{{allowed_gears}}

评分项短索引：
{{score_catalog_fenced}}

本批叶子节点、路径和评分引用：
{{leaf_payload_fenced}}"""

OUTLINE_WORD_LENGTH_V2 = PromptSpec(
    key="outline.word_length",
    version="v2",
    description="叶子篇幅档位分配（仅 complexity_hint）",
    system_template=COMMON_EXTRACT_GUARD + "\n\n" + _WORD_LENGTH_V2_BODY,
    user_template=_WORD_LENGTH_V2_USER,
    output_kind="json",
    temperature=0.1,
    max_tokens_policy="outline_word_length_1200",
    validator_name="WordLengthLlmOutput",
    industry_mode="complexity",
)

# ─── §6.13 outline.ai_edit v2（复用 generate 行业/事实约束 + 动作附加）───

_AI_EDIT_V2_BODY = """你是投标技术文件目录编辑助手。目录编辑须遵守与目录生成相同的内容来源与节点约束：下级节点优先从编写方向与采购清单派生；标题宜为 4–28 字短语；层级连续；score_refs 只能引用输入提供的评分项 ID；行业画像仅提供术语与角色边界，不得把画像通用工序当作差异化或优化内容去替代方向/清单已有的具体条目。

本任务中：若输入含章级编写方向或「采购需求/服务内容」清单，二者视为已确认展开依据与项目事实，可直接用于命名或细化节点。

只输出 JSON 数组，元素形如 {"title":"...","children":[...]}；不要 Markdown 围栏，不要解释。

当前动作：{{action}}

{{action_constraint}}"""

_AI_EDIT_V2_USER = """当前操作范围和原目录树：
{{outline_scope_fenced}}

相关评分项和目录依据：
{{outline_basis_fenced}}

项目硬事实：
{{hard_facts_fenced}}

{{user_requirements_block}}"""

OUTLINE_AI_EDIT_V2 = PromptSpec(
    key="outline.ai_edit",
    version="v2",
    description="目录 AI 扩展/优化/差异化",
    system_template="{{common_system_guard}}\n\n" + _AI_EDIT_V2_BODY,
    user_template=_AI_EDIT_V2_USER,
    output_kind="json",
    temperature=0.2,
    max_tokens_policy="outline_ai_edit_diff",
    validator_name="AiEditNestedOutput",
    industry_mode="full",
)

SPECS: dict[tuple[str, str], PromptSpec] = {
    ("outline.generate", "v1"): OUTLINE_GENERATE_V1,
    ("outline.generate", "v2"): OUTLINE_GENERATE_V2,
    ("outline.directions", "v2"): OUTLINE_DIRECTIONS_V2,
    ("outline.preview", "v2"): OUTLINE_PREVIEW_V2,
    ("outline.word_length", "v2"): OUTLINE_WORD_LENGTH_V2,
    ("outline.ai_edit", "v2"): OUTLINE_AI_EDIT_V2,
}

CURRENT: dict[str, str] = {
    "outline.generate": "v2",
    "outline.directions": "v2",
    "outline.preview": "v2",
    "outline.word_length": "v2",
    "outline.ai_edit": "v2",
}


def _fill(template: str, **kwargs: str) -> str:
    out = template
    for key, value in kwargs.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def _industry_system(
    spec: PromptSpec,
    *,
    biz_type: str | None,
    biz_subtype: str | None,
    biz_detail: str | None,
    extra: dict[str, str] | None = None,
) -> tuple[str, str | None, str | None]:
    profile_text = format_industry_profile_text(
        biz_type, subtype=biz_subtype, biz_detail=biz_detail
    ) or "（未指定工程类别）"
    guard = fill_common_system_guard(industry_profile=profile_text)
    vals = {"common_system_guard": guard}
    if extra:
        vals.update(extra)
    system = _fill(spec.system_template, **vals)
    profile = get_industry_profile(biz_type)
    return system, (profile.version if profile else None), industry_profile_label(biz_type)


def node_count_budget(chapter_count: int) -> tuple[int, int]:
    """动态节点预算：按章数估算，并保证 lo ≤ hi。

    对齐参考平台密度（每章约 21 个节点）：lo=n*8、hi=min(n*22, 220)。
    """
    n = max(0, int(chapter_count or 0))
    hi = min(max(n * 22, 22), 220)
    lo = max(n * 8, 8)
    if lo > hi:
        lo = hi
    return lo, hi


def allocate_batch_node_budgets(
    total_chapters: int, batch_sizes: list[int]
) -> list[tuple[int, int]]:
    """按批章数比例切分全树 node_count_budget；每批 hi 保底 16（合计可因此放大）。"""
    if not batch_sizes:
        return []
    global_lo, global_hi = node_count_budget(total_chapters)
    weights = [max(1, int(s)) for s in batch_sizes]
    total_weight = sum(weights)
    result: list[tuple[int, int]] = []
    used_lo = 0
    used_hi = 0
    n = len(weights)
    for i, w in enumerate(weights):
        if i == n - 1:
            b_lo = max(2, global_lo - used_lo)
            b_hi = max(16, global_hi - used_hi)
        else:
            b_hi = max(16, (global_hi * w) // total_weight)
            b_lo = max(2, (global_lo * w) // total_weight)
            used_lo += b_lo
            used_hi += b_hi
        if b_lo > b_hi:
            b_lo = b_hi
        result.append((b_lo, b_hi))
    return result


def outline_max_tokens(node_count_max: int) -> int:
    return min(12000, max(1800, 600 + int(node_count_max) * 70))


# 重点章标题提示（篇幅/主题块/树预算共用，非语义门禁）
_PRIORITY_DIRECTION_MARKERS = ("关键点", "风险", "总体方案", "重点难点")


def is_priority_direction_chapter(title: str) -> bool:
    """标题命中关键点/风险/总体方案/重点难点 → 重点档（字数、主题块、树预算权重）。"""
    text = (title or "").strip()
    return bool(text) and any(m in text for m in _PRIORITY_DIRECTION_MARKERS)


def direction_char_budget(title: str) -> tuple[int, int]:
    """重点章 900–1600，其余 500–800。"""
    if is_priority_direction_chapter(title):
        return 900, 1600
    return 500, 800


def direction_char_budget_for_titles(titles: list[str]) -> tuple[int, int]:
    """一批内任一重点章则整批用重点档（避免混批时配额被掐死）。"""
    if any(is_priority_direction_chapter(t) for t in titles):
        return 900, 1600
    return 500, 800


def theme_block_budget(title: str) -> tuple[int, int]:
    """主题块数：总体方案 6–8（宽度铺开）；其他重点章 3–8；轻章 2–4。"""
    text = (title or "").strip()
    if "总体方案" in text:
        return 6, 8
    if is_priority_direction_chapter(text):
        return 3, 8
    return 2, 4


def theme_block_budget_for_titles(titles: list[str]) -> tuple[int, int]:
    """一批主题块档：有总体方案用 6–8；否则任一重点章用 3–8。"""
    if any("总体方案" in (t or "") for t in titles):
        return 6, 8
    if any(is_priority_direction_chapter(t) for t in titles):
        return 3, 8
    return 2, 4


def chapter_subtree_node_budget(
    title: str, *, total_chapters: int
) -> tuple[int, int]:
    """单章子树节点预算：与 gen_outline 分批预算同源（重点章权重×2）。

    其余章按轻章估权，避免单条权重吞掉全树预算。
    """
    n = max(1, int(total_chapters or 1))
    w = 2 if is_priority_direction_chapter(title) else 1
    weights = [w] + [1] * (n - 1)
    return allocate_batch_node_budgets(n, weights)[0]


def directions_max_tokens(chapter_count: int, *, chars_max: int = 800) -> int:
    """按本批章数与单章字数上限估算输出 token，避免重点章 finish_length。"""
    n = max(1, int(chapter_count or 1))
    per = max(1000, int(chars_max or 800) * 2)
    return min(8000, 500 + n * per)


def build_outline_system(basis_mode: str, *, max_level: int = 5) -> str:
    """兼容旧测试：返回 v1 风格 system（不再作为 CURRENT 实发）。"""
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


def _outline_spec(key: str, version: str | None = None) -> PromptSpec:
    ver = version or CURRENT[key]
    spec = SPECS.get((key, ver))
    if spec is None:
        raise PromptVersionUnavailableError(key, ver)
    return spec


def render_outline_generate(
    *,
    catalog_basis: str = "",
    directions: str = "",
    plan_excerpt: str = "",
    score_catalog: str = "",
    hard_facts: str = "",
    user_requirements: str = "",
    basis_mode: str = "score",
    catalog_style: str = "通用",
    target_depth: int = 4,
    node_count_min: int | None = None,
    node_count_max: int | None = None,
    chapter_count: int = 0,
    scope_mode: str = "整树",
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    # 兼容旧调用
    user_content: str | None = None,
    max_level: int = 5,
    temperature: float | None = None,
    max_tokens: int | None = None,
    version: str | None = None,
) -> RenderedPrompt:
    """装配 outline.generate；version=None 用 CURRENT。"""
    spec = _outline_spec("outline.generate", version)
    lo, hi = node_count_budget(chapter_count)
    if node_count_min is not None:
        lo = int(node_count_min)
    if node_count_max is not None:
        hi = int(node_count_max)
    depth = max(3, min(6, int(target_depth or max_level or 4)))
    system, profile_ver, profile_lbl = _industry_system(
        spec,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        extra={
            "target_depth": str(depth),
            "node_count_min": str(lo),
            "node_count_max": str(hi),
        },
    )
    tokens = max_tokens or outline_max_tokens(hi)
    if user_content is not None:
        return build_rendered_prompt(
            spec,
            system_content=system,
            user_content=user_content,
            temperature=temperature,
            max_tokens=tokens,
            industry_profile_version=profile_ver,
            industry_profile_label=profile_lbl,
        )
    req_block = wrap_user_requirements(user_requirements) or (
        "<USER_REQUIREMENTS>\n（无）\n</USER_REQUIREMENTS>"
    )
    user = _fill(
        spec.user_template,
        scope_mode=scope_mode,
        basis_mode=basis_mode or "score",
        catalog_style=catalog_style or "通用",
        target_depth=str(depth),
        node_count_min=str(lo),
        node_count_max=str(hi),
        catalog_basis_fenced=fence_untrusted(catalog_basis or "（无）", name="catalog_basis"),
        directions_fenced=fence_untrusted(directions or "（无）", name="directions"),
        plan_excerpt_fenced=fence_untrusted(plan_excerpt or "（无）", name="plan_excerpt"),
        score_catalog_fenced=fence_untrusted(score_catalog or "（无）", name="score_catalog"),
        hard_facts_fenced=fence_untrusted(hard_facts or "（无）", name="hard_facts"),
        user_requirements_block=req_block,
    )
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        temperature=temperature,
        max_tokens=tokens,
        industry_profile_version=profile_ver,
        industry_profile_label=profile_lbl,
    )


def render_outline_preview(
    *,
    catalog_basis: str = "",
    directions: str = "",
    plan_excerpt: str = "",
    score_catalog: str = "",
    hard_facts: str = "",
    user_requirements: str = "",
    basis_mode: str = "score",
    catalog_style: str = "通用",
    target_depth: int = 4,
    chapter_title: str = "",
    total_chapters: int = 1,
    node_count_min: int | None = None,
    node_count_max: int | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    """单章预览：节点预算与分批同源；max_tokens=outline_max_tokens(hi)。"""
    lo, hi = chapter_subtree_node_budget(
        chapter_title, total_chapters=total_chapters
    )
    if node_count_min is not None:
        lo = int(node_count_min)
    if node_count_max is not None:
        hi = int(node_count_max)
    if lo > hi:
        lo = hi
    depth = max(3, min(6, int(target_depth or 4)))
    system, profile_ver, profile_lbl = _industry_system(
        OUTLINE_PREVIEW_V2,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        extra={
            "target_depth": str(depth),
            "node_count_min": str(lo),
            "node_count_max": str(hi),
        },
    )
    req_block = wrap_user_requirements(user_requirements) or (
        "<USER_REQUIREMENTS>\n（无）\n</USER_REQUIREMENTS>"
    )
    user = _fill(
        OUTLINE_PREVIEW_V2.user_template,
        scope_mode="单个依据章",
        basis_mode=basis_mode or "score",
        catalog_style=catalog_style or "通用",
        target_depth=str(depth),
        node_count_min=str(lo),
        node_count_max=str(hi),
        catalog_basis_fenced=fence_untrusted(catalog_basis or "（无）", name="catalog_basis"),
        directions_fenced=fence_untrusted(directions or "（无）", name="directions"),
        plan_excerpt_fenced=fence_untrusted(plan_excerpt or "（无）", name="plan_excerpt"),
        score_catalog_fenced=fence_untrusted(score_catalog or "（无）", name="score_catalog"),
        hard_facts_fenced=fence_untrusted(hard_facts or "（无）", name="hard_facts"),
        user_requirements_block=req_block,
    )
    tokens = max_tokens if max_tokens is not None else outline_max_tokens(hi)
    return build_rendered_prompt(
        OUTLINE_PREVIEW_V2,
        system_content=system,
        user_content=user,
        temperature=temperature,
        max_tokens=tokens,
        industry_profile_version=profile_ver,
        industry_profile_label=profile_lbl,
    )


def render_outline_directions(
    *,
    chapters_payload: str,
    plan_excerpt: str = "",
    relevant_context: str = "",
    user_requirements: str = "",
    chapter_count: int = 1,
    direction_chars_min: int = 500,
    direction_chars_max: int = 800,
    theme_blocks_min: int = 2,
    theme_blocks_max: int = 4,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    version: str | None = None,
) -> RenderedPrompt:
    spec = _outline_spec("outline.directions", version)
    system, profile_ver, profile_lbl = _industry_system(
        spec,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        extra={
            "direction_chars_min": str(direction_chars_min),
            "direction_chars_max": str(direction_chars_max),
            "theme_blocks_min": str(theme_blocks_min),
            "theme_blocks_max": str(theme_blocks_max),
        },
    )
    req_block = wrap_user_requirements(user_requirements) or (
        "<USER_REQUIREMENTS>\n（无）\n</USER_REQUIREMENTS>"
    )
    user = _fill(
        spec.user_template,
        chapters_payload_fenced=fence_untrusted(chapters_payload, name="chapters_payload"),
        plan_excerpt_fenced=fence_untrusted(plan_excerpt or "（无）", name="plan_excerpt"),
        relevant_context_fenced=fence_untrusted(
            relevant_context or "（无）", name="relevant_context"
        ),
        user_requirements_block=req_block,
    )
    tokens = max_tokens or directions_max_tokens(
        chapter_count, chars_max=direction_chars_max
    )
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        temperature=temperature,
        max_tokens=tokens,
        industry_profile_version=profile_ver,
        industry_profile_label=profile_lbl,
    )


def render_outline_word_length(
    *,
    allowed_gears: str,
    score_catalog: str = "",
    leaf_payload: str = "",
    biz_type: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> RenderedPrompt:
    """仅注入 complexity_hint，不加载完整 Profile。"""
    profile = get_industry_profile(biz_type)
    hint = profile.complexity_hint if profile else "按评分权重与内容独立性判断，不使用预设行业复杂度"
    system = _fill(
        OUTLINE_WORD_LENGTH_V2.system_template,
        complexity_hint=hint,
        allowed_gears=allowed_gears,
    )
    user = _fill(
        OUTLINE_WORD_LENGTH_V2.user_template,
        allowed_gears=allowed_gears,
        score_catalog_fenced=fence_untrusted(score_catalog or "（无）", name="score_catalog"),
        leaf_payload_fenced=fence_untrusted(leaf_payload or "（无）", name="leaf_payload"),
    )
    return build_rendered_prompt(
        OUTLINE_WORD_LENGTH_V2,
        system_content=system,
        user_content=user,
        temperature=temperature,
        max_tokens=max_tokens or 1200,
        industry_profile_version=profile.version if profile else None,
        industry_profile_label=industry_profile_label(biz_type),
    )


_AI_EDIT_ACTION_CONSTRAINTS = {
    "expand": (
        "expand：只为指定父节点生成恰好 {{count}} 个直接子节点；不得修改父节点及其他节点；"
        "返回数组中每个元素为直接子节点，相对嵌套深度不超过 {{max_depth}}。"
    ),
    "optimize": (
        "optimize：只优化指定子树的标题、顺序和必要层级；保留原有评分引用和业务含义；"
        "返回单一根节点及其完整子树（数组仅含一个根元素）。"
    ),
    "differentiate": (
        "differentiate：根据用户要求调整指定范围；未点名的节点保持不变；"
        "禁止把“差异化”理解为增加无依据行业工序；"
        "优先实例化方向/清单中的具体部位与工序。"
    ),
}


def ai_edit_max_tokens(action: str, *, count: int = 3, all_l1: bool = False) -> int:
    if action == "expand":
        return min(1800, 400 + max(1, count) * 260)
    if action == "optimize":
        return 2200
    # differentiate
    if all_l1:
        return 3000
    return 3000


def render_outline_ai_edit(
    *,
    action: str,
    outline_scope: str,
    outline_basis: str = "",
    hard_facts: str = "",
    user_requirements: str = "",
    count: int = 3,
    max_depth: int = 2,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    all_l1: bool = False,
    temperature: float | None = None,
    max_tokens: int | None = None,
    version: str | None = None,
) -> RenderedPrompt:
    """装配 outline.ai_edit；version=None 用 CURRENT。"""
    spec = _outline_spec("outline.ai_edit", version)
    constraint_tpl = _AI_EDIT_ACTION_CONSTRAINTS.get(
        action, _AI_EDIT_ACTION_CONSTRAINTS["differentiate"]
    )
    constraint = _fill(
        constraint_tpl,
        count=str(max(1, int(count))),
        max_depth=str(max(1, int(max_depth))),
    )
    system, profile_ver, profile_lbl = _industry_system(
        spec,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        extra={"action": action, "action_constraint": constraint},
    )
    req_block = wrap_user_requirements(user_requirements) or (
        "<USER_REQUIREMENTS>\n（无）\n</USER_REQUIREMENTS>"
    )
    user = _fill(
        spec.user_template,
        outline_scope_fenced=fence_untrusted(outline_scope or "（空）", name="outline_scope"),
        outline_basis_fenced=fence_untrusted(outline_basis or "（无）", name="outline_basis"),
        hard_facts_fenced=fence_untrusted(hard_facts or "（无）", name="hard_facts"),
        user_requirements_block=req_block,
    )
    tokens = max_tokens or ai_edit_max_tokens(action, count=count, all_l1=all_l1)
    return build_rendered_prompt(
        spec,
        system_content=system,
        user_content=user,
        temperature=temperature,
        max_tokens=tokens,
        industry_profile_version=profile_ver,
        industry_profile_label=profile_lbl,
    )
