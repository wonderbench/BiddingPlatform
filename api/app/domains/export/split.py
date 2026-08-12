"""按一级章分册：切分子树与大纲级别提升（纯函数）。"""

from __future__ import annotations

# (outline_level, title, content_md, outline_node_id)
Section = tuple[int, str, str | None, str]


def split_sections_by_l1(
    sections: list[Section],
) -> list[tuple[str, str, list[Section]]]:
    """按 level==1 切分，返回 [(l1_id, l1_title, sub_sections), ...]（含该 L1 自身）。"""
    result: list[tuple[str, str, list[Section]]] = []
    current_id: str | None = None
    current_title = ""
    current: list[Section] = []
    for sec in sections:
        level, title, _content, node_id = sec[0], sec[1], sec[2], sec[3]
        if int(level) == 1:
            if current_id is not None:
                result.append((current_id, current_title, current))
            current_id = str(node_id)
            current_title = str(title)
            current = [sec]
        elif current_id is not None:
            current.append(sec)
        # L1 之前的孤儿节点忽略
    if current_id is not None:
        result.append((current_id, current_title, current))
    return result


def promote_outline_levels(sections: list[Section]) -> list[Section]:
    """分册内级别提升：原 L1→0（文档章题）、L2→H1、L3→H2、L4+→H3/加粗段。"""
    out: list[Section] = []
    for level, title, content, node_id in sections:
        out.append((max(int(level) - 1, 0), title, content, node_id))
    return out


def filter_sections_for_l1(
    sections: list[Section],
    l1_node_id: str,
) -> list[Section]:
    """取出指定 L1 及其子树；无匹配时返回空列表。"""
    for lid, _title, subs in split_sections_by_l1(sections):
        if lid == l1_node_id:
            return list(subs)
    return []
