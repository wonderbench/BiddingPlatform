"""目录 AI 扩展/优化/差异化 Prompt（切片 E：走 registry render）。"""

from __future__ import annotations

from app.domains.outline.models import OutlineNode
from app.integrations.llm.prompts.outline import (
    ai_edit_max_tokens,
    render_outline_ai_edit,
)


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


def build_ai_edit_rendered(
    *,
    action: str,
    outline_scope: str,
    outline_basis: str = "",
    hard_facts: str = "",
    user_require: str = "",
    catalog_style: str | None = None,
    count: int = 3,
    max_depth: int = 2,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    all_l1: bool = False,
    version: str | None = None,
):
    """统一装配 RenderedPrompt；catalog_style 并入用户要求旁注。"""
    style = (catalog_style or "").strip()
    require = (user_require or "").strip()
    if style:
        require = f"目录风格：{style}。\n{require}".strip()
    return render_outline_ai_edit(
        action=action,
        outline_scope=outline_scope,
        outline_basis=outline_basis,
        hard_facts=hard_facts,
        user_requirements=require,
        count=count,
        max_depth=max_depth,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        all_l1=all_l1,
        max_tokens=ai_edit_max_tokens(action, count=count, all_l1=all_l1),
        version=version,
    )


# 兼容旧测试/调用：保留函数名，但内部已不再单独拼 system
def expand_system_prompt(*, max_depth: int, count: int) -> str:
    rendered = render_outline_ai_edit(
        action="expand",
        outline_scope="（占位）",
        count=count,
        max_depth=max_depth,
    )
    return rendered.messages[0].content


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
    style = (catalog_style or "").strip()
    require = user_require.strip() or "（无额外要求，按招文与锚点语义合理扩展）"
    if style:
        require = f"目录风格：{style}。\n操作：增加{action}。\n{require}"
    else:
        require = f"操作：增加{action}。\n{require}"
    require += (
        f"\n锚点标题：{anchor_title}\n锚点层级：L{anchor_level}\n"
        f"生成数量：{count}；相对最大深度：{max_depth}"
    )
    rendered = render_outline_ai_edit(
        action="expand",
        outline_scope=subtree_text or "（空）",
        outline_basis=parse_ctx[:2400] if parse_ctx else "",
        user_requirements=require,
        count=count,
        max_depth=max_depth,
    )
    return rendered.messages[1].content


def optimize_system_prompt() -> str:
    return render_outline_ai_edit(
        action="optimize", outline_scope="（占位）"
    ).messages[0].content


def optimize_user_prompt(
    *,
    subtree_text: str,
    parse_ctx: str,
    user_require: str,
    catalog_style: str | None,
) -> str:
    style = (catalog_style or "").strip()
    require = user_require.strip()
    if style:
        require = f"目录风格：{style}。\n{require}"
    return render_outline_ai_edit(
        action="optimize",
        outline_scope=subtree_text or "（空）",
        outline_basis=parse_ctx[:2400] if parse_ctx else "",
        user_requirements=require,
    ).messages[1].content


def diff_system_prompt(*, all_l1: bool) -> str:
    return render_outline_ai_edit(
        action="differentiate",
        outline_scope="（占位）",
        all_l1=all_l1,
    ).messages[0].content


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
    style = (catalog_style or "").strip()
    scope = "全部一级章节" if all_l1 else "指定节点子树"
    prefix = f"范围：{scope}。"
    if start_level is not None:
        prefix += f"差异化起始层级：L{start_level}。"
    if style:
        prefix = f"目录风格：{style}。{prefix}"
    return render_outline_ai_edit(
        action="differentiate",
        outline_scope=subtree_text or "（空）",
        outline_basis=parse_ctx[:2400] if parse_ctx else "",
        user_requirements=f"{prefix}\n{require}",
        all_l1=all_l1,
    ).messages[1].content
