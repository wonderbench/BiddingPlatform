"""章节地图：一次切章 + 角色标注，供各抽取模块按角色取章。

最小实现：按 ATX/真章标题切分，用标题词 + 章内轻量信号打角色。
不替代各模块业务规则；仅收敛「锚到哪一章」的分歧。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.region_locate import is_cross_ref_title, is_true_chapter_title

# 角色：announcement / notice / front_table / procurement / score / contract / format / other
Role = str

_ATX_HEADING_RE = re.compile(
    r"(?m)^(#{1,3})\s+(?:\*\*|<strong>)?(?P<title>[^\n]{1,120})"
)
_PLAIN_CHAPTER_RE = re.compile(
    r"(?m)^(?P<title>第[一二三四五六七八九十百千零〇两\d]+[章节篇][^\n]{0,60})"
)

_ROLE_TITLE_RULES: list[tuple[Role, tuple[str, ...]]] = [
    ("announcement", ("招标公告", "采购公告", "投标邀请", "竞争性磋商公告")),
    ("front_table", ("须知前附表", "前附表")),
    ("notice", ("投标人须知", "投标须知", "磋商须知", "供应商须知")),
    (
        "score",
        (
            "评标办法",
            "评分标准",
            "综合评分",
            "评分细则",
            "评标标准",
            "详细评审",
            "评审办法",
        ),
    ),
    (
        "procurement",
        (
            "采购需求",
            "项目需求",
            "服务需求",
            "招标范围",
            "工作内容",
            "服务内容",
            "工程概况",
            "项目概况",
        ),
    ),
    ("contract", ("专用合同条款", "通用合同条款", "合同条款", "政府采购合同")),
    ("format", ("投标文件格式", "响应文件格式", "附件")),
]

_NOTICE_BOILERPLATE_RE = re.compile(
    r"招标投标法|不得弄虚作假|串通投标|公平竞争"
)


def _label_role(title: str, body: str) -> Role:
    """标题优先；弱标题（概况）用章内信号纠偏。"""
    t = (title or "").strip()
    b = body or ""
    # 交叉引用不当真章角色
    if is_cross_ref_title(t):
        return "other"

    for role, keys in _ROLE_TITLE_RULES:
        if any(k in t for k in keys):
            # 须知内嵌「1.1 项目概况」类：标题含概况但正文是套话 → notice
            if role == "procurement" and any(k in t for k in ("项目概况", "工程概况")):
                if _NOTICE_BOILERPLATE_RE.search(b[:800]) and not any(
                    k in b[:1200] for k in ("招标范围", "服务内容", "工作内容", "采购内容")
                ):
                    return "notice"
            return role

    # 标题无命中：看正文表/关键词（轻量）
    head = b[:1500]
    if any(k in head for k in ("评分因素", "评审因素", "分值", "最大值")) and "<table" in head.lower():
        return "score"
    if any(k in head for k in ("招标范围", "服务内容", "工作内容")):
        return "procurement"
    return "other"


def build_chapter_map(markdown_text: str) -> list[dict[str, Any]]:
    """切章并标注角色。每项：title/level/start/end/text/role。"""
    text = markdown_text or ""
    if not text.strip():
        return []

    marks: list[tuple[int, int, str]] = []  # start, level, title
    for m in _ATX_HEADING_RE.finditer(text):
        title = (m.group("title") or "").strip()
        title = re.sub(r"</?strong>|^\*\*|\*\*$", "", title).strip()
        if not title:
            continue
        level = len(m.group(1) or "#")
        marks.append((m.start(), level, title))

    # 无 ATX 时补「第N章」纯文本标题
    if not marks:
        for m in _PLAIN_CHAPTER_RE.finditer(text):
            title = (m.group("title") or "").strip()
            if title:
                marks.append((m.start(), 1, title))

    if not marks:
        return [
            {
                "title": "",
                "level": 0,
                "start": 0,
                "end": len(text),
                "text": text,
                "role": _label_role("", text),
            }
        ]

    marks.sort(key=lambda x: x[0])
    chapters: list[dict[str, Any]] = []
    for i, (start, level, title) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        body = text[start:end]
        chapters.append(
            {
                "title": title,
                "level": level,
                "start": start,
                "end": end,
                "text": body,
                "role": _label_role(title, body),
            }
        )
    return chapters


def chapters_by_role(chapters: list[dict[str, Any]], role: Role) -> list[dict[str, Any]]:
    return [c for c in chapters if c.get("role") == role]


def join_role_text(
    chapters: list[dict[str, Any]],
    role: Role,
    *,
    max_chars: int = 20000,
) -> str:
    """拼接某角色章正文，超长均分截断。"""
    matched = chapters_by_role(chapters, role)
    if not matched:
        return ""
    if len(matched) == 1:
        return (matched[0].get("text") or "")[:max_chars]
    budget = max(500, max_chars // len(matched))
    parts = [(c.get("text") or "")[:budget] for c in matched]
    return "\n\n".join(parts)


def true_chapter_titles(chapters: list[dict[str, Any]]) -> list[str]:
    """调试/测试用：仅真章标题。"""
    return [
        str(c.get("title") or "")
        for c in chapters
        if is_true_chapter_title(str(c.get("title") or ""))
    ]
