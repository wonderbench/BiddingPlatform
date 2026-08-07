"""Markdown 轻量结构化 stub：标题 / 概况摘要，评分与否决项留空。"""

from __future__ import annotations

import re
from typing import Any


def extract_structure_from_markdown(text: str, source_name: str | None = None) -> dict[str, Any]:
    """从 Markdown 抽最小结构，供后续规划步骤使用。"""
    lines = [ln.rstrip() for ln in text.splitlines()]
    title = _first_heading(lines) or (source_name or "未命名招文")
    sections = _section_titles(lines)
    overview_paras = _overview_paragraphs(lines, limit=8)

    overview = {
        "title": title,
        "summary": "\n".join(overview_paras) if overview_paras else title,
        "sections": sections,
        "source_name": source_name,
    }
    return {
        "overview": overview,
        "scores": [],
        "veto": [],
        "quality": {
            "source": "markdown_heuristic",
            "section_count": len(sections),
            "char_count": len(text),
            "notes": "轻量启发式抽取；评分项/否决项由 LLM 增强或手动补录",
        },
    }


def _first_heading(lines: list[str]) -> str | None:
    for ln in lines:
        m = re.match(r"^#{1,3}\s+(.+)$", ln.strip())
        if m:
            return m.group(1).strip()
    # 取首个非空非代码行
    for ln in lines:
        s = ln.strip()
        if s and not s.startswith("```"):
            return s[:120]
    return None


def _section_titles(lines: list[str]) -> list[str]:
    titles: list[str] = []
    for ln in lines:
        m = re.match(r"^#{1,3}\s+(.+)$", ln.strip())
        if m:
            titles.append(m.group(1).strip())
            continue
        # 中文序号标题：一、… / 1. …
        m2 = re.match(r"^([一二三四五六七八九十百千]+[、．.]|\d+[、．.])\s*(.+)$", ln.strip())
        if m2:
            titles.append(m2.group(0).strip()[:120])
    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for t in titles:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:80]


def _overview_paragraphs(lines: list[str], limit: int = 8) -> list[str]:
    paras: list[str] = []
    buf: list[str] = []
    for ln in lines:
        s = ln.strip()
        if not s:
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        if s.startswith("#") or s.startswith("```"):
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        buf.append(s)
        if len(paras) >= limit:
            break
    if buf and len(paras) < limit:
        paras.append(" ".join(buf))
    return paras[:limit]
