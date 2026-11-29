"""章节上下文：规划节匹配与评分/需求/证据片段筛选。"""

from __future__ import annotations

import re
from typing import Any


from app.domains.parse.procurement_scope import (
    format_requirements_for_prompt,
    normalize_scope_items,
)
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context_budget import format_priority_score_details
from app.domains.plan.chapter_context.text import _HEADING_RE, _clean


# 评分/需求模糊匹配最低分；低于此阈值视为无命中，不注入无关项
_SCORE_MATCH_THRESHOLD = 2.0


# 轻量同义词（章名 token ↔ 评分/需求表述）
_LIGHT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "造价": ("成本",),
    "成本": ("造价",),
    "进度": ("工期",),
    "工期": ("进度",),
    "取样": ("采样",),
    "采样": ("取样",),
}


def extract_plan_sections(plan_md: str) -> list[tuple[str, str]]:
    """将规划 Markdown 拆成 (heading, body) 列表。"""
    text = plan_md or ""
    if not text.strip():
        return []
    matches = list(_HEADING_RE.finditer(text))
    if not matches:
        return []
    sections: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        heading = _clean(m.group(2))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if heading:
            sections.append((heading, body))
    return sections


def _title_tokens(title: str) -> list[str]:
    """粗分中文标题词，去掉常见序号前缀。"""
    s = _clean(title)
    s = re.sub(r"^[一二三四五六七八九十百千零〇两\d]+[、\.．]\s*", "", s)
    s = re.sub(r"^[（(][一二三四五六七八九十\d]+[）)]\s*", "", s)
    # 2+ 汉字片段
    parts = re.findall(r"[\u4e00-\u9fff]{2,}", s)
    return parts or ([s] if s else [])


def match_plan_section(sections: list[tuple[str, str]], chapter_title: str) -> str:
    """模糊/包含匹配规划节正文；无命中返回空串，绝不回退 plan[:2000]。"""
    needle = _clean(chapter_title)
    if not needle or not sections:
        return ""
    tokens = _title_tokens(needle)

    best_body = ""
    best_score = 0
    for heading, body in sections:
        h = _clean(heading)
        score = 0
        if needle and (needle in h or h in needle):
            score += 10
        for tok in tokens:
            if tok and tok in h:
                score += max(2, min(6, len(tok)))
        # 正文中出现章名也给弱分，但低于标题命中
        if needle and needle in (body or "")[:400]:
            score += 1
        if score > best_score:
            best_score = score
            best_body = body or ""
    if best_score < 2:
        return ""
    return best_body.strip()


def _char_bigrams(text: str) -> set[str]:
    s = _clean(text)
    if len(s) < 2:
        return {s} if s else set()
    return {s[i : i + 2] for i in range(len(s) - 1)}


def _expand_synonym_needles(tokens: list[str]) -> list[str]:
    """章名 token + 轻量同义词，去重保序。"""
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        candidates = [tok]
        if tok in _LIGHT_SYNONYMS:
            candidates.extend(_LIGHT_SYNONYMS[tok])
        for key, syns in _LIGHT_SYNONYMS.items():
            if key in tok:
                candidates.append(key)
                candidates.extend(syns)
            for syn in syns:
                if syn in tok:
                    candidates.append(syn)
                    candidates.append(key)
        for c in candidates:
            c = (c or "").strip()
            if c and c not in seen:
                seen.add(c)
                out.append(c)
    return out


def _fuzzy_overlap_score(haystack: str, needles: list[str]) -> float:
    """子串优先，其次字符 bigram / token 重叠；含轻量同义词扩展。"""
    text = haystack or ""
    if not text or not needles:
        return 0.0
    expanded = _expand_synonym_needles(needles)
    text_bigrams = _char_bigrams(text)
    score = 0.0
    seen: set[str] = set()
    for n in expanded:
        if not n or n in seen:
            continue
        seen.add(n)
        if n in text:
            score += float(max(2, min(6, len(n))))
            continue
        nb = _char_bigrams(n)
        if not nb or not text_bigrams:
            continue
        inter = len(nb & text_bigrams)
        ratio = inter / len(nb)
        if ratio >= 0.5 and inter >= 1:
            score += ratio * min(4.0, float(len(n)))
    return score


def _chapter_needles(chapter_title: str, work_object: str) -> list[str]:
    tokens = _title_tokens(chapter_title)
    if work_object and work_object != "其他":
        tokens = list(dict.fromkeys([*tokens, work_object]))
    return tokens


def _filter_overlapping_scores(
    scores: Any,
    *,
    chapter_title: str,
    work_object: str,
    prefer_refs: list[str] | tuple[str, ...] | None = None,
    limit: int = 8,
) -> str:
    items = normalize_score_items(scores)
    if not items:
        return ""
    ref_set = {str(x).strip() for x in (prefer_refs or []) if str(x).strip()}
    if ref_set:
        picked = [it for it in items if str(it.get("id") or "").strip() in ref_set]
        if picked:
            return format_priority_score_details(picked, limit=limit, detail_limit=100)
    tokens = _chapter_needles(chapter_title, work_object)
    ranked: list[tuple[float, dict[str, Any]]] = []
    for item in items:
        blob = f"{item.get('name') or ''} {item.get('detail') or ''} {item.get('section') or ''}"
        sc = _fuzzy_overlap_score(blob, tokens)
        if sc >= _SCORE_MATCH_THRESHOLD:
            ranked.append((sc, item))
    ranked.sort(key=lambda x: x[0], reverse=True)
    picked = [it for _, it in ranked[:limit]]
    if not picked:
        # 无达标重叠时返回空，禁止注入前几条无关评分
        return ""
    return format_priority_score_details(picked, limit=limit, detail_limit=100)


def _filter_overlapping_requirements(
    scope: dict[str, Any] | None,
    *,
    chapter_title: str,
    work_object: str,
    limit: int = 12,
) -> str:
    if not isinstance(scope, dict):
        return ""
    items = normalize_scope_items(scope)
    tokens = _chapter_needles(chapter_title, work_object)
    matched: list[dict[str, Any]] = []
    for item in items:
        blob = f"{item.get('title') or ''} {item.get('detail') or ''} {item.get('work_object') or ''}"
        sc = _fuzzy_overlap_score(blob, tokens)
        if sc >= _SCORE_MATCH_THRESHOLD or (
            work_object != "其他" and item.get("work_object") == work_object
        ):
            matched.append(item)
    if not matched:
        # 无章级词面重叠时仍注入全局短清单，避免管理章空上下文
        return format_requirements_for_prompt(
            scope, purpose="directions", limit=limit, max_chars=1000
        )
    slim = {
        "summary": scope.get("summary"),
        "items": matched[:limit],
    }
    return format_requirements_for_prompt(
        slim, purpose="directions", limit=limit, max_chars=1200
    )




def _window_around_hits(text: str, tokens: list[str], width: int) -> str:
    """在截断预算内优先取命中块扩窗；无命中则文首。"""
    body = text or ""
    if len(body) <= width:
        return body.strip()
    hit_at: int | None = None
    for tok in tokens:
        if not tok:
            continue
        i = body.find(tok)
        if i >= 0:
            hit_at = i if hit_at is None else min(hit_at, i)
    if hit_at is None:
        return body[:width].strip()
    half = max(width // 2, 1)
    start = max(0, hit_at - half)
    end = min(len(body), start + width)
    start = max(0, end - width)
    snippet = body[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(body):
        snippet = snippet + "…"
    return snippet


def _evidence_snippets(
    regions: list[dict[str, Any]],
    *,
    chapter_title: str,
    work_object: str,
    per_region: int = 400,
) -> str:
    """按标题切块 + 轻量相似度取合同/标准窗口；无命中不回退各区文首。

    合同区在 5000 截断之上对命中块扩窗（不做全文入库）。
    """
    tokens = _chapter_needles(chapter_title, work_object)
    ranked: list[tuple[float, str]] = []
    for region in regions:
        key = str(region.get("key") or "")
        if key not in ("procurement", "contract", "front_table"):
            continue
        label = str(region.get("label") or key)
        body = str(region.get("text") or "")
        if not body.strip():
            continue
        # 合同区：整区命中扩窗优先（仍受区域已有 5000 截断约束）
        if key == "contract" and tokens:
            sc = _fuzzy_overlap_score(body[:1200], tokens)
            if sc >= _SCORE_MATCH_THRESHOLD or any(tok in body for tok in tokens):
                snip = _window_around_hits(body, tokens, max(per_region, 600))
                if snip:
                    ranked.append((max(sc, _SCORE_MATCH_THRESHOLD), f"【{label}】{snip}"))
                continue
        chunks: list[str] = []
        buf: list[str] = []
        for line in body.splitlines():
            if _HEADING_RE.match(line) or (not line.strip() and buf):
                if buf:
                    chunks.append("\n".join(buf).strip())
                    buf = []
                if line.strip():
                    buf.append(line)
            else:
                buf.append(line)
        if buf:
            chunks.append("\n".join(buf).strip())
        if not chunks:
            chunks = [body[:per_region]]
        for chunk in chunks:
            if not chunk:
                continue
            sc = _fuzzy_overlap_score(chunk[:800], tokens)
            if sc < _SCORE_MATCH_THRESHOLD:
                if not any(tok in chunk for tok in tokens):
                    continue
                sc = max(sc, _SCORE_MATCH_THRESHOLD)
            snippet = _window_around_hits(chunk, tokens, per_region)
            if snippet:
                ranked.append((sc, f"【{label}】{snippet}"))
    ranked.sort(key=lambda x: x[0], reverse=True)
    parts = [p for _, p in ranked[:3]]
    return "\n".join(parts)
