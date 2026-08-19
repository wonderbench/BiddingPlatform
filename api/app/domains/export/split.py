"""按一级章分册：切分子树、大纲级别提升与升格后标题序号（纯函数）。"""

from __future__ import annotations

import re

# (outline_level, title, content_md, outline_node_id)
Section = tuple[int, str, str | None, str]

# 目录常见序号：第x节 / （一） / 一、 / 1. / 1、
_TITLE_PREFIX_RE = re.compile(
    r"^(?:"
    r"第[一二三四五六七八九十百千0-9]+[章节条款项]\s*"
    r"|[（(][一二三四五六七八九十百千0-9]+[)）]\s*"
    r"|[0-9]+(?:\.[0-9]+)*[、．.]\s*"
    r"|[一二三四五六七八九十百千]+[、．.]\s*"
    r")"
)


def cn_numeral(n: int) -> str:
    """正整数转中文数词（1–99）；超出则退回阿拉伯数字。"""
    if n <= 0:
        return str(n)
    if n < 10:
        return "一二三四五六七八九"[n - 1]
    if n == 10:
        return "十"
    if n < 20:
        return "十" + "一二三四五六七八九"[n - 11]
    if n < 100:
        tens, ones = divmod(n, 10)
        head = ("一二三四五六七八九"[tens - 1] if tens > 1 else "") + "十"
        return head if ones == 0 else head + "一二三四五六七八九"[ones - 1]
    return str(n)


def strip_heading_number_prefix(title: str) -> str:
    """去掉标题前的序号；若整段都是序号则原样返回。"""
    raw = (title or "").strip()
    s = raw
    while True:
        nxt = _TITLE_PREFIX_RE.sub("", s, count=1).strip()
        if not nxt or nxt == s:
            return s
        s = nxt


def apply_promoted_heading_numbers(sections: list[Section]) -> list[Section]:
    """分册升格后：H1→「第x节 名称」，H2→「一、 名称」；章题（level 0）不改。

    二级序号在每个一级节内重计。已有「（一）」「1.」等前缀先剥再编号。
    """
    out: list[Section] = []
    h1_i = 0
    h2_i = 0
    for level, title, content, node_id in sections:
        lv = int(level)
        if lv == 1:
            h1_i += 1
            h2_i = 0
            bare = _TITLE_PREFIX_RE.sub("", (title or "").strip(), count=1).strip()
            numbered = f"第{cn_numeral(h1_i)}节 {bare}" if bare else f"第{cn_numeral(h1_i)}节"
            out.append((lv, numbered, content, node_id))
        elif lv == 2:
            h2_i += 1
            bare = _TITLE_PREFIX_RE.sub("", (title or "").strip(), count=1).strip()
            mark = f"{cn_numeral(h2_i)}、"
            numbered = f"{mark} {bare}" if bare else mark
            out.append((lv, numbered, content, node_id))
        else:
            out.append((lv, title, content, node_id))
    return out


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
