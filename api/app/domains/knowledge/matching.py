"""知识库章节匹配：限定范围内 chunk FTS 召回 + 标题权重打分（无向量库）。

写作期望条目已预分块入库（knowledge_chunks / knowledge_chunk_fts）；
若某条目 chunk 索引为空，匹配时会尝试一次按文件重建（兼容迁移前数据），
正式环境请先跑 scripts/rebuild_knowledge_chunks.py。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.models import KnowledgeChunk, KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository

# 单篇摘录与总预算，避免撑爆章节 Prompt
EXCERPT_PER_ITEM = 1200
EXCERPT_TOTAL_BUDGET = 3200
MATCH_LIMIT = 3
FTS_RECALL_LIMIT = 24
CHUNKS_PER_ITEM = 2
MIN_CHUNK_SCORE = 2
# 证据表有界摘录（短于 Prompt 块）
EVIDENCE_EXCERPT_LIMIT = 500
RETRIEVER_VERSION = "k2_chunk_fts_v1"

_TEXT_SUFFIXES = (".md", ".markdown", ".txt")
_STOP_BIGRAMS = frozenset(
    {
        "方案",
        "技术",
        "标书",
        "投标",
        "招标",
        "文件",
        "说明",
        "专篇",
        "章节",
        "内容",
        "要求",
        "措施",
        "保证",
        "管理",
        "组织",
        "体系",
        "详细",
        "完整",
        "科学",
        "合理",
    }
)
# 标准编号廉价精确匹配（GB/T、JTG、CJJ 等）
_STANDARD_NO = re.compile(
    r"(?:"
    r"GB/?T?\s*[0-9]{1,5}(?:\.[0-9]+)?(?:-[0-9]{2,4})?"
    r"|JTG[/\s]?[A-Z]?\s*[0-9]{1,4}(?:\.[0-9]+)?(?:-[0-9]{2,4})?"
    r"|CJJ[/\s]?[A-Z]?\s*[0-9]{1,4}(?:\.[0-9]+)?(?:-[0-9]{2,4})?"
    r"|JT/?T\s*[0-9]{1,4}(?:\.[0-9]+)?(?:-[0-9]{2,4})?"
    r"|SL\s*[0-9]{1,4}(?:\.[0-9]+)?(?:-[0-9]{2,4})?"
    r")",
    re.IGNORECASE,
)


@dataclass
class KnowledgeHit:
    id: str
    title: str


@dataclass
class KnowledgeFragment:
    """实际写入 Prompt 的片段，供证据落库。"""

    knowledge_item_id: str
    knowledge_title: str
    chunk_id: str | None
    heading_path: str
    excerpt_text: str
    item_content_hash: str | None
    prompt_order: int


@dataclass
class KnowledgeMatchResult:
    text: str
    hits: list[KnowledgeHit] = field(default_factory=list)
    fragments: list[KnowledgeFragment] = field(default_factory=list)
    unused_reason: str | None = None
    retrieval_mode: str | None = None
    retriever_version: str = RETRIEVER_VERSION


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text.lower())
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def _score_title(chapter_title: str, item_title: str) -> int:
    """标题/片段重叠打分（亦用于 chunk 粗排）。"""
    ct = re.sub(r"\s+", "", chapter_title.strip().lower())
    it = re.sub(r"\s+", "", item_title.strip().lower())
    if not ct or not it:
        return 0
    if ct in it or it in ct:
        return 10
    grams = _bigrams(ct) - _STOP_BIGRAMS
    if not grams:
        return 0
    return sum(1 for g in grams if g in it)


def _extract_terms(text: str) -> list[str]:
    """与 FTS 词法对齐的查询词，供 chunk 打分。"""
    q = fts.build_fts_query(text)
    if not q:
        return []
    parts = [p.strip().strip('"').replace('""', '"') for p in q.split(" OR ")]
    return [p for p in parts if p]


def _extract_standard_nos(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _STANDARD_NO.finditer(text or ""):
        raw = re.sub(r"\s+", "", match.group(0)).upper().replace("GB/T", "GB/T")
        key = raw.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(raw)
    return found


def _score_chunk(query: str, terms: list[str], heading: str, body: str) -> int:
    hay_head = heading or ""
    hay_body = body or ""
    score = _score_title(query, hay_head)
    if not terms:
        score += _score_title(query, hay_body[:200])
        return score
    head_l = hay_head.lower()
    body_l = hay_body.lower()
    for term in terms:
        tl = term.lower()
        if tl in head_l:
            score += 3
        elif tl in body_l:
            score += 1
    return score


def _is_text_path(path: str) -> bool:
    lower = path.lower()
    return any(lower.endswith(suf) for suf in _TEXT_SUFFIXES)


def _read_text(abs_path: Path) -> str | None:
    if not abs_path.is_file():
        return None
    try:
        raw = abs_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        try:
            raw = abs_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    text = raw.strip()
    return text or None


def resolve_item_body(files_root: Path, item: KnowledgeItem) -> str:
    """索引正文：优先 parsed_md，其次原文本文件。"""
    if item.parsed_md_path:
        parsed = _read_text(files_root / item.parsed_md_path)
        if parsed:
            return parsed
    if _is_text_path(item.path):
        return _read_text(files_root / item.path) or ""
    return ""


def _format_block(item_title: str, heading: str, body: str, budget: int) -> str | None:
    remain = budget
    if remain <= 40:
        return None
    label = f"{item_title} · {heading}" if heading else item_title
    content = body if body else heading
    if not content.strip():
        return None
    if len(content) > remain:
        content = content[:remain] + "\n…（摘录已截断）"
    return f"### {label}\n{content}"


def _ensure_chunks_for_items(
    db: Session,
    items: list[KnowledgeItem],
    files_root: Path,
) -> None:
    """兼容：chunk 索引为空时按文件一次性重建（写作正式路径应已入库预分块）。"""
    if not items:
        return
    existing = {c.knowledge_item_id for c in chunking.list_chunks_for_items(db, [i.id for i in items])}
    for item in items:
        if item.id in existing:
            continue
        body = resolve_item_body(files_root, item)
        if body.strip():
            chunking.rebuild_item_chunks(db, item, body=body)


def match_knowledge_excerpts(
    db: Session,
    user_id: str,
    chapter_title: str,
    *,
    score_query_text: str | None = None,
    explicit_ids: list[str] | None = None,
    mode: str | None = None,
    selected_ids: list[str] | None = None,
    limit: int = MATCH_LIMIT,
) -> KnowledgeMatchResult:
    """限定范围 + chunk FTS 召回，返回 Prompt 摘录与命中条目（仅 id/title）。

    mode:
      - none：不召回
      - selected：仅白名单 ID（严格，不 FTS 补召回、无标题占位）
      - auto：所有者可见 ready 资料上 chunk FTS；无强相关时不注入标题清单
    explicit_ids 为历史别名，等价于 mode=selected + selected_ids。
    user_id 应为项目所有者（project.user_id），非 Job 操作者。
    """
    resolved_mode = (mode or "").strip() or None
    whitelist = list(selected_ids) if selected_ids else None
    if whitelist is None and explicit_ids:
        whitelist = list(explicit_ids)
        resolved_mode = resolved_mode or "selected"
    if resolved_mode is None:
        resolved_mode = "selected" if whitelist else "auto"

    if resolved_mode == "none":
        return KnowledgeMatchResult(
            text="",
            hits=[],
            unused_reason="mode_none",
            retrieval_mode=resolved_mode,
        )

    repo = KnowledgeRepository(db)
    query = f"{chapter_title} {score_query_text or ''}".strip()
    terms = _extract_terms(query)
    standards = _extract_standard_nos(query)
    files_root = Path(get_settings().FILES_ROOT)

    fts.ensure_chunk_schema(db)

    # 1) 解析条目范围
    if resolved_mode == "selected":
        if not whitelist:
            return KnowledgeMatchResult(
                text="",
                hits=[],
                unused_reason="empty_selection",
                retrieval_mode=resolved_mode,
            )
        scoped_items = repo.get_by_ids_for_match(list(whitelist), user_id)
        if not scoped_items:
            return KnowledgeMatchResult(
                text="",
                hits=[],
                unused_reason="no_visible_items",
                retrieval_mode=resolved_mode,
            )
        scope_ids = [item.id for item in scoped_items]
        by_id = {item.id: item for item in scoped_items}
        _ensure_chunks_for_items(db, scoped_items, files_root)
        # selected：范围内全部块打分（FTS 弱命中时仍可用白名单正文）
        candidates = chunking.list_chunks_for_items(db, scope_ids)
    else:
        # auto：chunk FTS 全局召回，再按所有者可见性过滤
        fts_hits = fts.search_chunks(
            db,
            query,
            item_ids=None,
            limit=max(FTS_RECALL_LIMIT, limit * CHUNKS_PER_ITEM * 4),
        )
        hit_item_ids = []
        seen_items: set[str] = set()
        candidate_ids = []
        for cid, iid, _rank in fts_hits:
            candidate_ids.append(cid)
            if iid not in seen_items:
                seen_items.add(iid)
                hit_item_ids.append(iid)
        scoped_items = repo.get_by_ids_for_match(hit_item_ids, user_id)
        if not scoped_items and not standards:
            # 无 FTS 命中时再扫标准编号需可见条目；暂无近期 ready 作兜底范围
            if standards:
                scoped_items = repo.list_ready_for_match(user_id, limit=80)
                _ensure_chunks_for_items(db, scoped_items, files_root)
            else:
                return KnowledgeMatchResult(
                    text="",
                    hits=[],
                    unused_reason="no_strong_chunk",
                    retrieval_mode=resolved_mode,
                )
        by_id = {item.id: item for item in scoped_items}
        scope_ids = list(by_id.keys())
        _ensure_chunks_for_items(db, scoped_items, files_root)
        all_chunks = chunking.list_chunks_for_items(db, scope_ids)
        by_chunk = {c.id: c for c in all_chunks}
        allowed = set(scope_ids)
        candidates = [
            by_chunk[cid]
            for cid in candidate_ids
            if cid in by_chunk and by_chunk[cid].knowledge_item_id in allowed
        ]
        if standards:
            std_lower = [s.lower() for s in standards]
            seen = {c.id for c in candidates}
            # 标准号可能不在 FTS 词法内：在可见 ready 块上补扫
            if not all_chunks:
                ready = repo.list_ready_for_match(user_id, limit=80)
                _ensure_chunks_for_items(db, ready, files_root)
                for item in ready:
                    by_id.setdefault(item.id, item)
                all_chunks = chunking.list_chunks_for_items(db, list(by_id.keys()))
            for chunk in all_chunks:
                if chunk.id in seen:
                    continue
                hay = f"{chunk.heading_path}\n{chunk.body_text}".lower()
                if any(s in hay for s in std_lower):
                    candidates.append(chunk)
                    seen.add(chunk.id)

    if not candidates:
        return KnowledgeMatchResult(
            text="",
            hits=[],
            unused_reason="no_strong_chunk",
            retrieval_mode=resolved_mode,
        )

    # 3–4) 标准编号加分 + 标题权重大于正文
    scored: list[tuple[int, KnowledgeChunk, KnowledgeItem]] = []
    for chunk in candidates:
        item = by_id.get(chunk.knowledge_item_id)
        if item is None:
            continue
        score = _score_chunk(query, terms, chunk.heading_path, chunk.body_text)
        if standards:
            hay = f"{chunk.heading_path}\n{chunk.body_text}".lower()
            for std in standards:
                if std.lower() in hay:
                    score += 12
        if score >= MIN_CHUNK_SCORE:
            scored.append((score, chunk, item))
    scored.sort(key=lambda x: (-x[0], x[1].chunk_index))

    if not scored:
        return KnowledgeMatchResult(
            text="",
            hits=[],
            unused_reason="no_strong_chunk",
            retrieval_mode=resolved_mode,
        )

    # 5–6) 每篇上限 + 总预算；只注入真实正文
    blocks: list[str] = []
    hit_refs: list[KnowledgeHit] = []
    fragments: list[KnowledgeFragment] = []
    used = 0
    used_ids: set[str] = set()
    per_item_count: dict[str, int] = {}
    per_item_used: dict[str, int] = {}
    items_added = 0
    prompt_order = 0

    for _score, chunk, item in scored:
        if resolved_mode == "auto" and item.id not in used_ids and items_added >= limit:
            continue
        if per_item_count.get(item.id, 0) >= CHUNKS_PER_ITEM:
            continue
        remain_total = EXCERPT_TOTAL_BUDGET - used
        if remain_total <= 80:
            break
        remain_item = EXCERPT_PER_ITEM - per_item_used.get(item.id, 0)
        if remain_item <= 40:
            continue
        per_budget = min(remain_item, remain_total)
        block = _format_block(item.title, chunk.heading_path, chunk.body_text, per_budget)
        if not block:
            continue
        if len(block) > remain_total:
            block = block[:remain_total] + "\n…（摘录已截断）"
        blocks.append(block)
        used += len(block)
        per_item_used[item.id] = per_item_used.get(item.id, 0) + len(block)
        per_item_count[item.id] = per_item_count.get(item.id, 0) + 1
        excerpt = (chunk.body_text or "").strip()
        if len(excerpt) > EVIDENCE_EXCERPT_LIMIT:
            excerpt = excerpt[:EVIDENCE_EXCERPT_LIMIT] + "…"
        prompt_order += 1
        fragments.append(
            KnowledgeFragment(
                knowledge_item_id=item.id,
                knowledge_title=item.title,
                chunk_id=chunk.id,
                heading_path=chunk.heading_path or "",
                excerpt_text=excerpt,
                item_content_hash=item.content_hash,
                prompt_order=prompt_order,
            )
        )
        if item.id not in used_ids:
            hit_refs.append(KnowledgeHit(id=item.id, title=item.title))
            used_ids.add(item.id)
            items_added += 1

    if not blocks:
        return KnowledgeMatchResult(
            text="",
            hits=[],
            unused_reason="no_strong_chunk",
            retrieval_mode=resolved_mode,
        )
    return KnowledgeMatchResult(
        text="\n\n".join(blocks),
        hits=hit_refs,
        fragments=fragments,
        retrieval_mode=resolved_mode,
    )
