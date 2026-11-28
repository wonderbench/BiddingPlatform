"""已有方案扩写：Markdown 分节与标题映射（纯函数，无 IO）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

_HEADING_RE = re.compile(r"(?m)^(#{1,6})\s+(.+?)\s*#*\s*$")
_CN_NUM = "一二三四五六七八九十百千零〇两"
# 逐层剥离标题前缀编号：第一章 / （一） / 一、 / 1.2.3 / 1) 等
_NUMBERING_RES = (
    re.compile(rf"^第[0-9{_CN_NUM}]+[章节篇部分条款]"),
    re.compile(rf"^[（(][0-9{_CN_NUM}]+[）)]"),
    re.compile(rf"^[0-9{_CN_NUM}]+[、，,]"),
    re.compile(r"^[0-9]+(?:[.．][0-9]+)+[.．)）]?"),
    re.compile(r"^[0-9]+(?:[.．)）]|(?=\s))"),
    re.compile(rf"^[{_CN_NUM}]+[.．](?=\D)"),
)
_PUNCT_RE = re.compile(r"[\s　（）()\[\]【】《》<>.,，。、:：;；!！?？\-—_·*`'\"“”‘’]+")

FUZZY_THRESHOLD = 0.8


@dataclass(frozen=True)
class Section:
    index: int
    title: str
    level: int
    body: str


def split_sections(markdown: str) -> list[Section]:
    """按标题切分；正文为本标题到下一个任意级别标题之间的文字，仅按标题映射。"""
    matches = list(_HEADING_RE.finditer(markdown or ""))
    sections: list[Section] = []
    for i, m in enumerate(matches):
        title = (m.group(2) or "").strip()
        if not title:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        sections.append(
            Section(
                index=len(sections),
                title=title,
                level=len(m.group(1)),
                body=markdown[m.end() : end].strip(),
            )
        )
    return sections


def normalize_title(title: str) -> str:
    """去编号、标点与空白后的比较键。"""
    text = (title or "").strip()
    for _ in range(4):
        before = text
        for pattern in _NUMBERING_RES:
            text = pattern.sub("", text).lstrip()
        if text == before:
            break
    return _PUNCT_RE.sub("", text).casefold()


@dataclass(frozen=True)
class Match:
    leaf_id: str
    section_index: int
    confidence: float
    kind: str  # exact | normalized | fuzzy


def match_leaves(
    leaves: list[tuple[str, str]],
    sections: list[Section],
) -> dict[str, Match]:
    """leaves=[(leaf_id,title)]；空正文章节不参与。精确 → 归一化 → 保守相似度，章节只用一次。"""
    candidates = [s for s in sections if s.body]
    used: set[int] = set()
    result: dict[str, Match] = {}

    def _pass(key_fn, kind: str, confidence: float) -> None:
        for leaf_id, title in leaves:
            if leaf_id in result:
                continue
            key = key_fn(title)
            if not key:
                continue
            for sec in candidates:
                if sec.index not in used and key_fn(sec.title) == key:
                    used.add(sec.index)
                    result[leaf_id] = Match(leaf_id, sec.index, confidence, kind)
                    break

    _pass(lambda t: (t or "").strip(), "exact", 1.0)
    _pass(normalize_title, "normalized", 0.95)

    pairs: list[tuple[float, int, str, int]] = []
    for order, (leaf_id, title) in enumerate(leaves):
        if leaf_id in result:
            continue
        lk = normalize_title(title)
        if len(lk) < 2:
            continue
        for sec in candidates:
            if sec.index in used:
                continue
            sk = normalize_title(sec.title)
            if len(sk) < 2:
                continue
            ratio = SequenceMatcher(None, lk, sk).ratio()
            if ratio >= FUZZY_THRESHOLD:
                pairs.append((ratio, order, leaf_id, sec.index))
    for ratio, _order, leaf_id, sec_index in sorted(pairs, key=lambda p: (-p[0], p[1], p[3])):
        if leaf_id in result or sec_index in used:
            continue
        used.add(sec_index)
        result[leaf_id] = Match(leaf_id, sec_index, round(ratio, 2), "fuzzy")
    return result
