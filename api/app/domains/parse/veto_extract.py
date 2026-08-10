"""否决/废标条款规则抽取（与评分表通道独立）。

从招文 Markdown 抓取含「投标无效 / 废标 / 否决 / 无效响应」等后果表述的短条款。
不调用付费 API；结果可与 LLM veto 合并去重。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.score_items import normalize_score_items

# 统一词表：政府采购常见「无效响应」，工程招标常见「废标/投标无效」
_VETO_KEYWORDS = r"投标无效|废标|否决|无效投标|无效响应|不予受理|拒绝其投标"
_VETO_LINE_RE = re.compile(rf"(?m)^.{{0,200}}?(?:{_VETO_KEYWORDS}).{{0,120}}$")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean(text: str) -> str:
    t = _TAG_RE.sub("", text or "")
    return _WS_RE.sub(" ", t).strip()


def extract_veto_rules(markdown_text: str, *, limit: int = 40) -> list[dict[str, Any]]:
    """规则抽取否决类条款；返回 ScoreItem 兼容形状。"""
    text = markdown_text or ""
    if not text.strip():
        return []
    # 先按段落切，再在短窗内匹配
    chunks = re.split(r"\n{2,}|(?=^#{1,3}\s)", text, flags=re.M)
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for chunk in chunks:
        plain = _clean(chunk)
        if len(plain) < 8 or len(plain) > 800:
            # 过长块再按句切
            sentences = re.split(r"[。；;\n]", plain)
        else:
            sentences = [plain]
        for sent in sentences:
            s = sent.strip(" 。；;·-")
            if len(s) < 8 or len(s) > 400:
                continue
            if not re.search(_VETO_KEYWORDS, s):
                continue
            # 跳过纯目录/交叉引用噪音
            if s.startswith("见") or "详见" in s[:6]:
                continue
            key = s[:80]
            if key in seen:
                continue
            seen.add(key)
            name = s[:40] + ("…" if len(s) > 40 else "")
            hits.append(
                {
                    "name": name,
                    "detail": s,
                    "points": None,
                    "source": "rule_veto",
                    "confidence": 0.75,
                    "category": "veto",
                }
            )
            if len(hits) >= limit:
                return normalize_score_items(hits, default_source="rule_veto")
    return normalize_score_items(hits, default_source="rule_veto")


def merge_veto_lists(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按 detail/name 前缀去重合并。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for items in lists:
        for item in items or []:
            if not isinstance(item, dict):
                continue
            key = (str(item.get("detail") or item.get("name") or "").strip())[:100]
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(item)
    return out
