"""目录依据章覆盖校验：非 score 模式要求一级标题覆盖 catalog chapters。"""

from __future__ import annotations

import re

from app.domains.outline.models import OutlineNode

_LEADING_NUM = re.compile(r"^[\d一二三四五六七八九十百千]+[\.、．\s]+")
_WS = re.compile(r"\s+")


def normalize_outline_title(title: str) -> str:
    """去序数前缀与空白，供模糊匹配。"""
    text = _LEADING_NUM.sub("", (title or "").strip()).strip()
    return _WS.sub("", text)


def titles_fuzzy_match(a: str, b: str) -> bool:
    """归一化后相等，或一方包含另一方（长度≥2）。"""
    na = normalize_outline_title(a)
    nb = normalize_outline_title(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if len(na) >= 2 and len(nb) >= 2 and (na in nb or nb in na):
        return True
    return False


def missing_basis_chapters(
    nodes: list[OutlineNode],
    catalog_chapters: list[str],
) -> list[str]:
    """返回未在 level-1 标题中出现的依据章名。"""
    level1 = [n.title for n in nodes if int(n.level or 0) == 1]
    missing: list[str] = []
    for ch in catalog_chapters:
        title = str(ch or "").strip()
        if not title:
            continue
        if not any(titles_fuzzy_match(title, lt) for lt in level1):
            missing.append(title)
    return missing


def assert_basis_chapter_coverage(
    nodes: list[OutlineNode],
    *,
    basis_mode: str,
    catalog_chapters: list[str] | None,
) -> None:
    """basis_mode!=score 且有 catalog 时，一级目录必须覆盖全部依据章。"""
    if (basis_mode or "").strip() == "score":
        return
    chapters = [str(c).strip() for c in (catalog_chapters or []) if str(c).strip()]
    if not chapters:
        return
    missing = missing_basis_chapters(nodes, chapters)
    if missing:
        sample = "、".join(missing[:8])
        raise ValueError(
            f"目录一级标题未覆盖目录依据章：{sample}"
            + ("…" if len(missing) > 8 else "")
        )
