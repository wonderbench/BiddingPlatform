"""评分抽取：评分区定位、证据包、分块与评分项合并。"""

from __future__ import annotations

import logging
import re
from typing import Any


from app.domains.parse.region_locate import (
    is_cross_ref_title,
    pick_atx_start,
    pick_plain_anchor_start,
)

logger = logging.getLogger(__name__)


# 单段喂模上限；超长评分章拆多段。light 档整段跳过 LLM。
_CHUNK_LIMIT = 28000
_CHUNK_OVERLAP = 600
_MAX_CHUNKS = 12
# 「详细评审」常见于政府采购综合评分表标题
_SCORE_ANCHORS = (
    "评分标准",
    "评标办法",
    "综合评分",
    "评分细则",
    "评标标准",
    "详细评审",
)
# 优先 ATX 真标题（避免命中文首总目录里的「评分标准」）
_ATX_SCORE_RE = re.compile(
    r"(?m)^(#{1,3})\s+"
    r"(?:\*\*|<strong>)?"
    r"(?P<title>[^\n]{0,80}?(?:评分标准|评标办法|综合评分|评分细则|评标标准|详细评审)[^\n]*)"
)
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
_ATTACH_END_RE = re.compile(
    r"(?m)^(?:\*\*)?\s*附件\s*[0-9一二三四五六七八九十]+"
    r"|^#{1,3}\s+(?:\*\*)?附件"
)
_TRUNC_NOISE_RE = re.compile(
    r"[…\.]{0,3}\s*（?原文截断[^）\n]{0,40}）?|原文截断未显示"
)


def _markdown_window_for_scores(markdown_text: str, limit: int) -> str:
    """兼容旧测试：单窗回退。正式路径请用 _score_region_text。"""
    region = _score_region_text(markdown_text)
    if len(region) <= limit:
        return region
    return region[:limit] + "\n…（后文已截断）"


def _slice_from_start(text: str, start: int) -> str:
    """从锚点切到下一真章或附件。"""
    rest = text[start + 1 :]
    end_rel_candidates: list[int] = []
    m_ch = _NEXT_CHAPTER_RE.search(rest)
    if m_ch:
        end_rel_candidates.append(m_ch.start())
    m_att = _ATTACH_END_RE.search(rest)
    if m_att:
        end_rel_candidates.append(m_att.start())
    end = start + 1 + min(end_rel_candidates) if end_rel_candidates else len(text)
    if end <= start + 80:
        end = len(text)
    return text[start:end]


def _trim_score_body(body: str) -> str:
    """评分章正文止于附件/下一真章，避免夹带清单表。"""
    if not body or len(body) < 2:
        return body or ""
    rest = body[1:]
    end_rel: list[int] = []
    m_ch = _NEXT_CHAPTER_RE.search(rest)
    if m_ch:
        end_rel.append(m_ch.start())
    m_att = _ATTACH_END_RE.search(rest)
    if m_att:
        end_rel.append(m_att.start())
    if not end_rel:
        return body
    cut = 1 + min(end_rel)
    return body if cut <= 80 else body[:cut]


def _score_candidate_regions(markdown_text: str) -> list[str]:
    """收集多个评分候选区（表密度 + 锚词），避免只吃末个 ATX。

    优先章节地图 score 角色；再扫全部 ATX/纯文本锚，按内容信号排序。
    """
    text = markdown_text or ""
    if not text.strip():
        return []

    candidates: list[tuple[int, str]] = []
    seen_starts: set[int] = set()

    # 章节地图：评标/评分角色章（章内仍裁附件）
    try:
        from app.domains.parse.chapter_map import chapters_by_role, build_chapter_map

        cmap = build_chapter_map(text)
        for ch in chapters_by_role(cmap, "score"):
            body = _trim_score_body((ch.get("text") or "").strip())
            if len(body) < 80:
                continue
            start = int(ch.get("start") or 0)
            if start in seen_starts:
                continue
            seen_starts.add(start)
            candidates.append((_region_signal(body), body))
    except Exception:  # noqa: BLE001 — 地图失败时回退锚词
        logger.debug("score chapter_map unavailable", exc_info=True)

    # 全部 ATX 评分标题（不只取最后一个）
    for m in _ATX_SCORE_RE.finditer(text):
        start = m.start()
        if start in seen_starts:
            continue
        title = (m.group("title") or "").strip()
        if is_cross_ref_title(title):
            continue
        seen_starts.add(start)
        body = _slice_from_start(text, start)
        if len(body) >= 80:
            candidates.append((_region_signal(body), body))

    if not candidates:
        start = pick_atx_start(text, _ATX_SCORE_RE)
        if start is None:
            start = pick_plain_anchor_start(text, _SCORE_ANCHORS)
        if start is not None:
            body = _slice_from_start(text, start)
            candidates.append((_region_signal(body), body))

    if not candidates:
        return []

    candidates.sort(key=lambda x: x[0], reverse=True)
    # 至多 3 段，去重正文前缀
    out: list[str] = []
    seen_prefix: set[str] = set()
    for _, body in candidates:
        prefix = body[:120]
        if prefix in seen_prefix:
            continue
        seen_prefix.add(prefix)
        out.append(body)
        if len(out) >= 3:
            break
    return out


def _region_signal(body: str) -> int:
    """内容信号：表密度、分值字样、因素列表。"""
    score = 0
    tables = len(re.findall(r"<table\b", body, flags=re.I))
    score += tables * 40
    for kw in ("分值", "评分因素", "评审因素", "最大值", "满分", "详细评审"):
        if kw in body:
            score += 8
    # 「xx分」出现次数
    score += min(30, len(re.findall(r"\d+(?:\.\d+)?\s*分", body)))
    score += min(20, body.count("\n") // 20)
    return score


def build_score_evidence_pack(markdown_text: str, *, max_chars: int = 28000) -> str:
    """拼接评分证据包（多区域），供 LLM / 正文补抽使用。"""
    regions = _score_candidate_regions(markdown_text)
    if not regions:
        text = markdown_text or ""
        if len(text) <= _CHUNK_LIMIT * 2:
            return text
        half = _CHUNK_LIMIT
        return f"{text[:half]}\n…（中间已省略）\n{text[-half:]}"
    if len(regions) == 1:
        return regions[0][:max_chars]
    # 多区均分截断
    budget = max_chars // len(regions)
    parts = [r[:budget] for r in regions]
    return "\n\n——\n\n".join(parts)


def _score_region_text(markdown_text: str) -> str:
    """截取评分相关正文：多区域证据包优先，兼容旧单窗行为。

    丢弃「见第六章《评标标准》」类交叉引用，避免抽成否决项噪声。
    """
    pack = build_score_evidence_pack(markdown_text)
    if pack.strip():
        return pack
    text = markdown_text or ""
    if not text.strip():
        return ""
    start = pick_atx_start(text, _ATX_SCORE_RE)
    if start is None:
        start = pick_plain_anchor_start(text, _SCORE_ANCHORS)
    if start is None:
        if len(text) <= _CHUNK_LIMIT * 2:
            return text
        half = _CHUNK_LIMIT
        return f"{text[:half]}\n…（中间已省略）\n{text[-half:]}"
    return _slice_from_start(text, start)


def _iter_score_chunks(
    region: str,
    *,
    limit: int = _CHUNK_LIMIT,
    overlap: int = _CHUNK_OVERLAP,
    max_chunks: int = _MAX_CHUNKS,
) -> list[str]:
    """将评分区域切成有重叠的多段；尾部尽量贴齐章末。"""
    text = region or ""
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    step = max(limit - overlap, limit // 2)
    i = 0
    while i < len(text) and len(chunks) < max_chunks:
        end = min(len(text), i + limit)
        piece = text[i:end]
        if i > 0:
            piece = "…（接上段）\n" + piece
        if end < len(text) and len(chunks) + 1 < max_chunks:
            piece = piece + "\n…（下段续）"
        chunks.append(piece)
        if end >= len(text):
            return chunks
        i += step

    if chunks and i < len(text):
        tail = text[max(0, len(text) - limit) :]
        chunks[-1] = ("…（接上段）\n" + tail) if len(text) > limit else tail
    return chunks


def _norm_item_key(name: str) -> str:
    s = re.sub(r"\s+", "", (name or "").strip().lower())
    return re.sub(r"[：:、．.\-—_（）()【】\[\]]", "", s)


def _detail_quality(detail: str) -> tuple[int, int]:
    """(是否含截断噪声取反, 长度) —— 越大越好。"""
    d = detail or ""
    clean = 0 if _TRUNC_NOISE_RE.search(d) else 1
    return clean, len(d)


def merge_score_item_lists(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按名称合并多段抽取结果；优先无截断噪声、细则更长的条目。"""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for items in lists:
        for item in items:
            key = _norm_item_key(str(item.get("name") or ""))
            if not key:
                continue
            if key not in merged:
                merged[key] = item
                order.append(key)
                continue
            old = merged[key]
            if _detail_quality(str(item.get("detail") or "")) > _detail_quality(
                str(old.get("detail") or "")
            ):
                keep_id = old.get("id")
                neu = dict(item)
                if keep_id:
                    neu["id"] = keep_id
                merged[key] = neu
    return [merged[k] for k in order]


def _scrub_truncation_noise(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        detail = str(item.get("detail") or "")
        cleaned = _TRUNC_NOISE_RE.sub("", detail).strip()
        cleaned = re.sub(r"[…\.]{2,}\s*$", "", cleaned).strip()
        neu = dict(item)
        neu["detail"] = cleaned or detail
        out.append(neu)
    return out
