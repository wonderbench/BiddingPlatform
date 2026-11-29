"""规划上下文：目录/方向/章预览提示词与目录风格偏好。"""

from __future__ import annotations

import re





def outline_system_prompt(basis_mode: str, *, max_level: int = 5) -> str:
    """目录生成系统提示：统一走 Prompt registry（outline.generate 实发文案）。"""
    from app.integrations.llm.prompts.outline import build_outline_system

    return build_outline_system(basis_mode, max_level=max_level)


def directions_system_prompt() -> str:
    """批量章编写方向：委托 registry CURRENT（未注入行业时的公共底稿）。"""
    from app.integrations.llm.prompts import get_prompt
    from app.integrations.llm.prompts.base import fill_common_system_guard

    spec = get_prompt("outline.directions")
    guard = fill_common_system_guard(industry_profile="（未指定工程类别）")
    return (
        spec.system_template.replace("{{common_system_guard}}", guard)
        .replace("{{direction_chars_min}}", "500")
        .replace("{{direction_chars_max}}", "800")
    )


def directions_user_prompt(
    chapters: list[str],
    plan_excerpt: str,
    parse_ctx: str,
) -> str:
    """兼容旧测试的章名列表装配；生产路径走 render_outline_directions。"""
    chapter_lines = "\n".join(
        f"- id=ch{i + 1}｜{t}" for i, t in enumerate(chapters)
    )
    plan = (plan_excerpt or "（尚无写作规划）")[:2000]
    return (
        "请为以下章节生成编写方向。\n\n"
        f"章节、ID及相关评分点：\n{chapter_lines}\n\n"
        f"相关规划摘录：\n{plan}\n\n"
        f"项目硬事实与本批相关招文：\n{parse_ctx}\n\n"
        "<USER_REQUIREMENTS>\n（无）\n</USER_REQUIREMENTS>"
    )


def direction_one_system_prompt() -> str:
    return (
        "你是投标技术标撰写顾问。仅输出 JSON 对象，不要 Markdown 说明。"
        "字段：content（字符串，该章编写方向，约 500-800 个汉字；"
        "关键点/风险/总体方案/重点难点类可达 900-1400）。"
        "必须严格换行：「1.」「2.」主题块（通常 3–5 块，了解/认知类优先覆盖六维）"
        "与另起行的「(1)」「(2)」要点（每块至少 2 条）；"
        "禁止同行堆编号、禁止一段摘要；须引用招文具体指标。"
    )


def direction_one_user_prompt(
    chapter_title: str,
    plan_excerpt: str,
    parse_ctx: str,
    current_content: str | None = None,
    extra_require: str | None = None,
) -> str:
    plan = (plan_excerpt or "（尚无写作规划）")[:2000]
    prior = (current_content or "").strip()
    extra = (extra_require or "").strip()
    from app.integrations.llm.prompts.outline import direction_char_budget

    d_min, d_max = direction_char_budget(chapter_title)
    parts = [
        f"请为「{chapter_title}」重写一章编写方向。\n"
        f"输出 JSON：{{\"content\":\"…\"}}，content 约 {d_min}-{d_max} 汉字。\n"
        "强制格式（真实换行）：\n"
        "1. 主题块\n"
        "(1) 要点……\n"
        "(2) 要点……\n"
        "2. 主题块\n"
        "(1) ……\n"
        "(2) ……\n"
        "若章名侧重了解/认知/响应，优先六维："
        "概况与需求、作业内容、清单工序、资源配置、现场环境、管理机制"
        "（通常 3–5 块；每维至少 2 条 (1)(2)；不相关可省略）。\n"
        "禁止把多个 1. 2. 或 (1)(2) 写在同一行。\n\n",
        f"写作规划摘录：\n{plan}\n\n",
        f"招文信息：\n{parse_ctx}\n",
    ]
    if prior:
        # 仅保留风格参考，避免长旧文拖慢重写
        parts.append(f"\n当前编写方向（可参考结构，勿照抄拉长）：\n{prior[:700]}\n")
    if extra:
        parts.append(f"\n补充要求：\n{extra}\n")
    return "".join(parts)


def chapter_preview_system_prompt(max_level: int = 4) -> str:
    level = max(3, min(7, max_level))
    return (
        "你是投标技术标目录策划。仅输出 JSON 数组，不要 Markdown 说明。"
        "每项字段：title（字符串）、level（整数，从 1 起；1 为本章标题或一级节）。"
        "数组仅包含本章目录节点，按先序排列；可用扁平列表带 level，"
        f"勿输出其他章；展开深度约 {level} 级（level 最大值宜达到 {level}）。"
        "一级节标题宜带「一、」「二、」等序号风格（与章内相对，不含全书章号）。"
        "标题宜短；总节点宜精炼，避免同义重复。"
    )


def chapter_preview_user_prompt(
    chapter_title: str,
    direction_content: str,
    plan_excerpt: str,
    parse_ctx: str,
    *,
    catalog_style: str | None = None,
    catalog_level: int | None = None,
    extra_require: str | None = None,
) -> str:
    style = _normalize_catalog_style(catalog_style)
    hint = _CATALOG_STYLE_HINTS.get(style, _CATALOG_STYLE_HINTS["通用"])
    level = catalog_level if catalog_level is not None else 4
    level = max(3, min(7, level))
    plan = (plan_excerpt or "（尚无写作规划）")[:1800]
    direction = (direction_content or "（待补充）")[:2200]
    extra = (extra_require or "").strip()
    body = (
        f"请生成本章「{chapter_title}」的目录预览 JSON 数组。\n"
        f"目录风格：{style}——{hint}\n"
        f"目标层级：约 {level} 级（节点 level 覆盖到该深度）。\n\n"
        f"本章编写方向：\n{direction}\n\n"
        f"写作规划摘录：\n{plan}\n\n"
        f"招文信息：\n{parse_ctx}\n"
    )
    if extra:
        body += f"\n补充要求：\n{extra}\n"
    return body


def format_directions_block(items: list[tuple[str, str, str]] | list[tuple[str, str]]) -> str:
    """将章级编写方向格式化为目录生成 prompt 前缀。

    优先三元组 (chapter_key, title, content)；兼容历史二元组 (title, content)。
    单章过长时截断，避免目录 Job 上下文爆炸；保留编号结构头部即可。
    """
    if not items:
        return ""
    lines = []
    for idx, row in enumerate(items):
        if len(row) >= 3:
            chapter_key, title, content = row[0], row[1], row[2]
        else:
            chapter_key, title, content = "", row[0], row[1]
        body = (content or "").strip() or "（待补充）"
        if len(body) > 900:
            body = body[:900] + "…"
        key_part = f"chapter_key={chapter_key}｜" if (chapter_key or "").strip() else ""
        lines.append(f"{idx + 1}. {key_part}{title}：\n{body}")
    return "编写方向摘要：\n" + "\n\n".join(lines) + "\n\n"


def outline_user_prompt(
    *,
    plan_text: str,
    parse_ctx: str,
    basis_mode: str,
    catalog_style: str | None = None,
    catalog_level: int | None = None,
    chapter_depths: dict[str, int] | None = None,
    catalog_chapters: list[str] | None = None,
    directions_block: str | None = None,
) -> str:
    level = catalog_level if catalog_level is not None else 4
    level = max(3, min(6, level))
    chapter_n = 0
    if catalog_chapters:
        chapter_n = len([c for c in catalog_chapters if isinstance(c, str) and c.strip()])
    # 按章充分展开：章数×8 为下限暗示，避免旧版 8–25 总节点压扁树
    min_nodes = max(40, chapter_n * 8) if chapter_n else 40
    if basis_mode == "score":
        trail = (
            f"请生成技术标目录 JSON 数组：一级节点须与各评分章/编写方向一一对应并展开到约 {level} 级；"
            f"总节点数宜不少于 {min_nodes}，勿压成扁平短列表；"
            "招文中的评分要点已带 [id]，请在 score_refs 中引用。"
        )
    else:
        trail = (
            f"请生成技术标目录 JSON 数组：一级节点须覆盖「目录依据」主要条目并展开到约 {level} 级；"
            f"总节点数宜不少于 {min_nodes}，勿压成扁平短列表；"
            "评分 [id] 能映射则写入 score_refs。"
        )
    prefs = _format_catalog_prefs(
        catalog_style=catalog_style,
        catalog_level=catalog_level,
        chapter_depths=chapter_depths,
        catalog_chapters=catalog_chapters,
        plan_text=plan_text,
    )
    head = directions_block or ""
    return (
        f"{head}{prefs}写作规划：\n{plan_text[:2500]}\n\n招文信息：\n{parse_ctx}\n\n{trail}"
    )


# 目录风格短约束（与前端卡片文案对齐；无 VIP 档）
_CATALOG_STYLE_HINTS: dict[str, str] = {
    "通用": "均衡规范的通用结构，章节覆盖完整、层级清楚。",
    "简洁": "精简表达、突出重点，避免同义堆叠与过细拆分。",
    "专业": "多用行业术语与规范表述，体现专业深度。",
    "拆解": "优势导向、竞争性强，关键得分点拆细并前置响应。",
    "承诺": "结构严谨、措施可核验，承诺类表述具体可落地。",
}


def extract_plan_chapter_titles(md: str) -> list[str]:
    """规划稿回退：优先二级标题；跳过文档大标题式 H1。"""
    level1: list[str] = []
    level2: list[str] = []
    for raw in (md or "").splitlines():
        line = raw.strip()
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if not m:
            continue
        title = re.sub(r"\s+#+\s*$", "", m.group(2)).strip()
        if not title:
            continue
        depth = len(m.group(1))
        if depth == 1:
            level1.append(title)
        elif depth == 2:
            level2.append(title)
    if level2:
        return level2
    return [t for t in level1 if not _looks_like_plan_doc_title(t)]


def _looks_like_plan_doc_title(title: str) -> bool:
    t = title.strip()
    if not t:
        return True
    return ("规划方案" in t or "项目规划" in t) and len(t) >= 16


def _normalize_catalog_style(style: str | None) -> str:
    text = (style or "通用").strip()
    if text.endswith("型") and len(text) > 1:
        text = text[:-1]
    return text or "通用"


def _format_catalog_prefs(
    *,
    catalog_style: str | None,
    catalog_level: int | None,
    chapter_depths: dict[str, int] | None,
    catalog_chapters: list[str] | None,
    plan_text: str,
) -> str:
    if not catalog_style and catalog_level is None and not chapter_depths:
        return ""
    style = _normalize_catalog_style(catalog_style)
    level = catalog_level if catalog_level is not None else 3
    hint = _CATALOG_STYLE_HINTS.get(style, _CATALOG_STYLE_HINTS["通用"])
    lines = [
        f"目录偏好：风格「{style}」——{hint}",
        f"全局目标层级约 {level} 级（节点 level 尽量覆盖到该深度）。",
    ]
    # 优先用配置弹窗落库的评分项/依据章名，避免误用规划稿文档标题
    chapters = [c.strip() for c in (catalog_chapters or []) if isinstance(c, str) and c.strip()]
    if not chapters:
        chapters = extract_plan_chapter_titles(plan_text)
    if chapters and chapter_depths:
        detail_parts: list[str] = []
        for idx, title in enumerate(chapters):
            key = str(idx)
            depth = chapter_depths.get(key)
            if isinstance(depth, int) and 3 <= depth <= 7:
                detail_parts.append(f"「第{idx + 1}章 {title}→{depth}级」")
            else:
                detail_parts.append(f"「第{idx + 1}章 {title}→沿用全局」")
        if detail_parts:
            lines.append("分章深度：" + "；".join(detail_parts) + "。")
    return "\n".join(lines) + "\n\n"
