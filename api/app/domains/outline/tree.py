"""目录树构建与 LLM JSON 解析。"""

from __future__ import annotations

import json
import re
from uuid import uuid4

from app.domains.outline.models import OutlineNode
from app.domains.outline.schemas import OutlineNodeInput, OutlineNodePublic
from app.integrations.llm.base import LlmError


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
            score_refs=load_refs(row.score_refs_json),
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
                sort=item.sort if item.sort else idx,
                score_refs_json=dumps_refs(item.score_refs),
            )
        )
    return nodes


def _extract_json_array(text: str) -> list[dict]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start < 0 or end <= start:
        raise LlmError("模型未返回可解析的目录 JSON 数组")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LlmError("目录 JSON 解析失败，请手动编辑保存") from exc
    if not isinstance(data, list):
        raise LlmError("目录 JSON 应为数组")
    return [x for x in data if isinstance(x, dict)]


def nodes_from_llm_text(project_id: str, text: str, dumps_refs) -> list[OutlineNode]:
    """将 LLM 输出的扁平节点列表转为 OutlineNode（按 level 推断 parent）。"""
    raw_items = _extract_json_array(text)
    stack: list[tuple[int, str]] = []
    nodes: list[OutlineNode] = []

    for idx, item in enumerate(raw_items):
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
