"""目录 AI 扩展/优化/差异化 Prompt。"""

from __future__ import annotations

from app.domains.outline.models import OutlineNode


def _normalize_catalog_style(style: str | None) -> str:
    text = (style or "通用").strip()
    if text.endswith("型") and len(text) > 1:
        text = text[:-1]
    return text or "通用"


def serialize_subtree_text(
    flat: list[OutlineNode],
    root_id: str | None = None,
    *,
    only_l1: bool = False,
) -> str:
    """将目录扁平行序列化为缩进文本，供模型对照。"""
    by_parent: dict[str | None, list[OutlineNode]] = {}
    for node in flat:
        by_parent.setdefault(node.parent_id, []).append(node)
    for kids in by_parent.values():
        kids.sort(key=lambda n: (n.sort, n.level))

    lines: list[str] = []

    def walk(parent_id: str | None, depth: int) -> None:
        for node in by_parent.get(parent_id, []):
            if only_l1 and node.level != 1:
                continue
            lines.append(f"{'  ' * depth}{node.title}")
            if not only_l1:
                walk(node.id, depth + 1)

    if root_id is None:
        walk(None, 0)
    else:
        root = next((n for n in flat if n.id == root_id), None)
        if root is None:
            return ""
        lines.append(root.title)
        walk(root_id, 1)
    return "\n".join(lines)


def _style_hint(catalog_style: str | None) -> str:
    style = _normalize_catalog_style(catalog_style)
    return f"目录风格：{style}。"


def expand_system_prompt(*, max_depth: int, count: int) -> str:
    return (
        "你是投标方案目录编辑助手。根据锚点节点与用户要求，生成新的目录节点。"
        f"请生成恰好 {count} 个顶级新节点；每个节点可嵌套子节点，相对深度不超过 {max_depth}。"
        "只输出 JSON 数组，元素形如 {\"title\":\"...\",\"children\":[...]}；不要 markdown 围栏，不要解释。"
    )


def expand_user_prompt(
    *,
    mode: str,
    anchor_title: str,
    anchor_level: int,
    subtree_text: str,
    parse_ctx: str,
    user_require: str,
    catalog_style: str | None,
    max_depth: int,
    count: int,
) -> str:
    action = "子节点（挂在锚点下）" if mode == "add_child" else "同级节点（插在锚点之后）"
    require = user_require.strip() or "（无额外要求，按招文与锚点语义合理扩展）"
    return (
        f"{_style_hint(catalog_style)}\n"
        f"操作：增加{action}。\n"
        f"锚点标题：{anchor_title}\n"
        f"锚点层级：L{anchor_level}\n"
        f"生成数量：{count}；相对最大深度：{max_depth}\n"
        f"用户要求：{require}\n\n"
        f"锚点所在子树：\n{subtree_text or '（空）'}\n\n"
        f"招文摘录：\n{parse_ctx[:4000] or '（无）'}\n"
    )


def optimize_system_prompt() -> str:
    return (
        "你是投标方案目录优化助手。在保持覆盖面相近的前提下，改写给定子树的标题与结构，使其更清晰、可写。"
        "只输出 JSON 数组：单个元素为优化后的根节点 {\"title\":\"...\",\"children\":[...]}；不要 markdown，不要解释。"
    )


def optimize_user_prompt(
    *,
    subtree_text: str,
    parse_ctx: str,
    user_require: str,
    catalog_style: str | None,
) -> str:
    return (
        f"{_style_hint(catalog_style)}\n"
        f"用户优化要求（必须遵守）：{user_require.strip()}\n\n"
        f"待优化子树：\n{subtree_text or '（空）'}\n\n"
        f"招文摘录：\n{parse_ctx[:4000] or '（无）'}\n"
    )


def diff_system_prompt(*, all_l1: bool) -> str:
    if all_l1:
        return (
            "你是投标方案目录差异化助手。将全部一级章目录改写得更贴合本项目、减少套话，保持可写结构。"
            "只输出 JSON 数组，每个元素为一级节点 {\"title\":\"...\",\"children\":[...]}；不要 markdown，不要解释。"
        )
    return (
        "你是投标方案目录差异化助手。将给定子树改写得更贴合本项目、减少通用套话，保持覆盖面。"
        "只输出 JSON 数组：作为该节点下的替换子节点列表 {\"title\":\"...\",\"children\":[...]}；不要 markdown，不要解释。"
    )


def diff_user_prompt(
    *,
    subtree_text: str,
    parse_ctx: str,
    user_require: str,
    catalog_style: str | None,
    start_level: int | None,
    all_l1: bool,
) -> str:
    require = user_require.strip() or "（无额外要求：突出项目特征与可落地表述）"
    level_hint = ""
    if start_level is not None:
        level_hint = f"差异化起始层级：L{start_level}（该级及以下重点改写）。\n"
    scope = "全部一级章节" if all_l1 else "指定节点子树"
    return (
        f"{_style_hint(catalog_style)}\n"
        f"范围：{scope}\n"
        f"{level_hint}"
        f"用户要求：{require}\n\n"
        f"原目录：\n{subtree_text or '（空）'}\n\n"
        f"招文摘录：\n{parse_ctx[:4000] or '（无）'}\n"
    )
