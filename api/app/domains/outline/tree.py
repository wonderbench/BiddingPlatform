"""目录树构建与 LLM JSON 解析。"""

from __future__ import annotations

from uuid import uuid4

from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.schemas import OutlineNodeInput, OutlineNodePublic
from app.integrations.llm.base import LlmError
from app.integrations.llm.json_util import extract_json_array


def build_tree(flat: list[OutlineNode], load_refs) -> list[OutlineNodePublic]:
    by_id: dict[str, OutlineNodePublic] = {}
    roots: list[OutlineNodePublic] = []

    for row in flat:
        by_id[row.id] = OutlineNodePublic(
            id=row.id,
            parent_id=row.parent_id,
            title=row.title,
            level=row.level,
            target_words=row.target_words,
            sort=row.sort,
            chapter_key=getattr(row, "chapter_key", None),
            score_refs=load_refs(row.score_refs_json),
            word_length_basis=row.word_length_basis,
            write_meta=OutlineRepository.loads_write_meta(row.write_meta_json),
            children=[],
        )

    for row in flat:
        node = by_id[row.id]
        if row.parent_id and row.parent_id in by_id:
            by_id[row.parent_id].children.append(node)
        else:
            roots.append(node)

    def sort_children(nodes: list[OutlineNodePublic]) -> None:
        nodes.sort(key=lambda n: (n.sort, n.level))
        for child in nodes:
            sort_children(child.children)

    sort_children(roots)
    return roots


def flat_from_inputs(project_id: str, inputs: list[OutlineNodeInput], dumps_refs) -> list[OutlineNode]:
    nodes: list[OutlineNode] = []
    for idx, item in enumerate(inputs):
        nodes.append(
            OutlineNode(
                id=item.id or str(uuid4()),
                project_id=project_id,
                parent_id=item.parent_id,
                title=item.title.strip(),
                level=item.level,
                target_words=item.target_words,
                word_length_basis=item.word_length_basis,
                sort=item.sort if item.sort else idx,
                score_refs_json=dumps_refs(item.score_refs),
                write_meta_json=OutlineRepository.dumps_write_meta(item.write_meta),
            )
        )
    return nodes


def nodes_from_llm_items(project_id: str, raw_items: list, dumps_refs) -> list[OutlineNode]:
    """将扁平目录项（含 level）转为 OutlineNode；流式 peek 与终态共用。

    兼容两种形状：
    - 历史：title/level（按 level 栈推断 parent）
    - v2：node_key/parent_key/title/level（显式父子）
    """
    if raw_items and isinstance(raw_items[0], dict) and raw_items[0].get("node_key"):
        return nodes_from_key_tree(project_id, raw_items, dumps_refs)

    has_nested = any(
        isinstance(x, dict) and isinstance(x.get("children"), list) and x.get("children")
        for x in raw_items
    )
    flat_items = flatten_preview_items(raw_items) if has_nested else raw_items
    stack: list[tuple[int, str]] = []
    nodes: list[OutlineNode] = []

    for idx, item in enumerate(flat_items):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        level = int(item.get("level") or 1)
        level = max(1, min(6, level))
        target_words = int(item.get("target_words") or 0)
        node_id = str(uuid4())

        parent_id: str | None = None
        while stack and stack[-1][0] >= level:
            stack.pop()
        if stack:
            parent_id = stack[-1][1]
        stack.append((level, node_id))

        score_refs = item.get("score_refs")
        refs: list[str] | None = None
        if isinstance(score_refs, list):
            refs = [str(x) for x in score_refs]

        nodes.append(
            OutlineNode(
                id=node_id,
                project_id=project_id,
                parent_id=parent_id,
                title=title[:512],
                level=level,
                target_words=max(0, target_words),
                sort=idx,
                score_refs_json=dumps_refs(refs),
            )
        )

    if not nodes:
        raise LlmError("模型返回的目录为空，请手动编辑保存")
    return nodes


def nodes_from_key_tree(project_id: str, raw_items: list, dumps_refs) -> list[OutlineNode]:
    """将 node_key/parent_key 树转为 OutlineNode（DB 层仍用 uuid parent_id）。"""
    key_to_id: dict[str, str] = {}
    nodes: list[OutlineNode] = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        node_key = str(item.get("node_key") or "").strip()
        if not title or not node_key:
            continue
        level = int(item.get("level") or 1)
        level = max(1, min(6, level))
        node_id = str(uuid4())
        key_to_id[node_key] = node_id
        parent_key = item.get("parent_key")
        parent_id: str | None = None
        if parent_key is not None and str(parent_key).strip():
            parent_id = key_to_id.get(str(parent_key).strip())
        score_refs = item.get("score_refs")
        refs: list[str] | None = None
        if isinstance(score_refs, list):
            refs = [str(x) for x in score_refs]
        nodes.append(
            OutlineNode(
                id=node_id,
                project_id=project_id,
                parent_id=parent_id,
                title=title[:512],
                level=level,
                target_words=0,
                sort=idx,
                chapter_key=(
                    str(item.get("chapter_key")).strip()
                    if item.get("chapter_key")
                    else None
                ),
                score_refs_json=dumps_refs(refs),
            )
        )
    if not nodes:
        raise LlmError("模型返回的目录为空，请手动编辑保存")
    return nodes


def nodes_from_outline_dto(project_id: str, dto, dumps_refs) -> list[OutlineNode]:
    """OutlineLlmOutput → OutlineNode 列表。"""
    raw = [
        {
            "node_key": n.node_key,
            "parent_key": n.parent_key,
            "title": n.title,
            "level": n.level,
            "chapter_key": n.chapter_key,
            "score_refs": list(n.score_refs),
        }
        for n in dto.nodes
    ]
    return nodes_from_key_tree(project_id, raw, dumps_refs)


def nodes_from_llm_text(project_id: str, text: str, dumps_refs) -> list[OutlineNode]:
    """将 LLM 输出转为 OutlineNode：优先 JSON 对象 nodes，回退历史数组。"""
    from app.domains.outline.llm_schemas import OutlineLlmOutput
    from app.integrations.llm.json_util import extract_and_validate_object, extract_json_object

    # 优先 v2 对象
    try:
        raw_obj = extract_json_object(text, kind="目录")
        if isinstance(raw_obj, dict) and isinstance(raw_obj.get("nodes"), list):
            dto = OutlineLlmOutput.model_validate(raw_obj)
            return nodes_from_outline_dto(project_id, dto, dumps_refs)
    except Exception:
        pass
    # 历史：根数组
    raw_items = extract_json_array(text, kind="目录", hint="，请手动编辑保存")
    return nodes_from_llm_items(project_id, raw_items, dumps_refs)


def flatten_preview_items(items: list) -> list[dict]:
    """将带 children 的预览树压平为带 level 的列表。"""
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        base = {k: v for k, v in item.items() if k != "children"}
        out.append(base)
        children = item.get("children")
        if isinstance(children, list):
            out.extend(flatten_preview_items(children))
    return out


def nodes_from_preview_subtree(
    project_id: str,
    root_id: str,
    root_title: str,
    preview_items: list[dict],
    dumps_refs,
    sort_start: int = 0,
) -> list[OutlineNode]:
    """章内预览 level 从 1 起；落库为 L1 根下 level≥2 的子树。"""
    flat_items = flatten_preview_items(preview_items)
    stack: list[tuple[int, str]] = []
    nodes: list[OutlineNode] = []
    sort_idx = sort_start
    root_norm = root_title.strip()

    for item in flat_items:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        preview_level = int(item.get("level") or 1)
        preview_level = max(1, min(6, preview_level))
        if preview_level == 1 and title == root_norm:
            continue
        outline_level = preview_level if preview_level >= 2 else 2
        outline_level = min(6, outline_level)

        while stack and stack[-1][0] >= outline_level:
            stack.pop()
        parent_id = stack[-1][1] if stack else root_id

        node_id = str(uuid4())
        stack.append((outline_level, node_id))

        target_words = int(item.get("target_words") or 0)
        score_refs = item.get("score_refs")
        refs: list[str] | None = None
        if isinstance(score_refs, list):
            refs = [str(x) for x in score_refs]

        nodes.append(
            OutlineNode(
                id=node_id,
                project_id=project_id,
                parent_id=parent_id,
                title=title[:512],
                level=outline_level,
                target_words=max(0, target_words),
                sort=sort_idx,
                score_refs_json=dumps_refs(refs),
            )
        )
        sort_idx += 1

    return nodes
