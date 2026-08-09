"""招文章节区域起点：只认真章/小节标题，排除「见第五章」类交叉引用。

概况与评分抽取共用，避免各自复制「第 N 章优先」时误命中条款行。
"""

from __future__ import annotations

import re

# 标题主体以「第N章/节/篇」开头 → 真章
_TRUE_CHAPTER_TITLE_RE = re.compile(
    r"^(?:\*\*|__|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
# 句中出现章节号（非真章起笔）
_CHAPTER_ANYWHERE_RE = re.compile(
    r"第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
# 「见/对应第五章《…》」等交叉引用
_CROSS_REF_TITLE_RE = re.compile(
    r"(?:见|详见|参见|参阅|对应|对照|按照?|根据).{0,16}"
    r"第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)


def is_cross_ref_title(title: str) -> bool:
    """条款里点名某章，不是该章正文标题。"""
    t = (title or "").strip()
    if not t:
        return False
    if _CROSS_REF_TITLE_RE.search(t):
        return True
    # 章节号不在标题起笔 → 多半是引用（如「8.2 …第五章《采购需求》」）
    if _CHAPTER_ANYWHERE_RE.search(t) and not _TRUE_CHAPTER_TITLE_RE.match(t):
        return True
    return False


def is_true_chapter_title(title: str) -> bool:
    return bool(_TRUE_CHAPTER_TITLE_RE.match((title or "").strip()))


def pick_atx_start(
    text: str,
    atx_pattern: re.Pattern[str],
    *,
    title_group: str = "title",
) -> int | None:
    """从 ATX 命中里选区域起点：真章优先，取靠后命中；丢弃交叉引用。"""
    hits = list(atx_pattern.finditer(text or ""))
    if not hits:
        return None

    true_hits: list[re.Match[str]] = []
    soft_hits: list[re.Match[str]] = []
    for m in hits:
        title = m.group(title_group) if title_group in m.groupdict() else m.group(0)
        title = title or ""
        if is_cross_ref_title(title):
            continue
        if is_true_chapter_title(title):
            true_hits.append(m)
        else:
            soft_hits.append(m)

    chosen = (true_hits or soft_hits)
    if not chosen:
        return None
    # 正文真章通常在目录/须知之后
    return chosen[-1].start()


def pick_plain_anchor_start(
    text: str,
    anchors: tuple[str, ...],
    *,
    floor_ratio: float = 0.1,
    floor_cap: int = 8000,
) -> int | None:
    """无 ATX 时的纯文本锚点：偏后命中，并跳过交叉引用所在行。"""
    raw = text or ""
    if not raw.strip():
        return None
    positions: list[int] = []
    for key in anchors:
        cursor = 0
        while True:
            i = raw.find(key, cursor)
            if i < 0:
                break
            line_start = raw.rfind("\n", 0, i) + 1
            line_end = raw.find("\n", i)
            if line_end < 0:
                line_end = len(raw)
            line = raw[line_start:line_end]
            if not is_cross_ref_title(line):
                positions.append(i)
            cursor = i + len(key)
    if not positions:
        return None
    floor = min(int(len(raw) * floor_ratio), floor_cap)
    late = [p for p in positions if p >= floor]
    start = late[0] if late else positions[-1]
    nl = raw.rfind("\n", max(0, start - 120), start)
    if nl >= 0:
        start = nl + 1
    return start
