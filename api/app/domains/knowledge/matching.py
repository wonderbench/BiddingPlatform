"""知识库章节匹配：FTS5 召回 + ATX 标题分块打分摘录（无向量库）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge import fts
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.repository import KnowledgeRepository

# 单篇摘录与总预算，避免撑爆章节 Prompt
EXCERPT_PER_ITEM = 1200
EXCERPT_TOTAL_BUDGET = 3200
MATCH_LIMIT = 3
FTS_RECALL_LIMIT = 8
CHUNKS_PER_ITEM = 2
MIN_CHUNK_SCORE = 2

_TEXT_SUFFIXES = (".md", ".markdown", ".txt")
_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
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


@dataclass
class KnowledgeHit:
    id: str
    title: str


@dataclass
class KnowledgeMatchResult:
    text: str
    hits: list[KnowledgeHit] = field(default_factory=list)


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


def _split_atx_chunks(md: str) -> list[tuple[str, str]]:
    """按 ATX 标题切块，返回 (heading, body)。无标题时整篇为一块。"""
    matches = list(_ATX_HEADING.finditer(md))
    if not matches:
        return [("", md.strip())] if md.strip() else []

    chunks: list[tuple[str, str]] = []
    preface = md[: matches[0].start()].strip()
    if preface:
        chunks.append(("", preface))

    for i, match in enumerate(matches):
        heading = match.group(2).strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(md)
        body = md[start:end].strip()
        chunks.append((heading, body))
    return chunks


def _best_chunks_for_item(
    item: KnowledgeItem,
    files_root: Path,
    query: str,
    terms: list[str],
    *,
    per_item_budget: int,
    max_chunks: int = CHUNKS_PER_ITEM,
    allow_empty_stub: bool = False,
) -> list[str]:
    text = resolve_item_body(files_root, item)
    if not text:
        return [f"### {item.title}\n（该资料为非文本或无法读取，请结合标题自行引用）"]

    scored: list[tuple[int, str, str]] = []
    for heading, body in _split_atx_chunks(text):
        score = _score_chunk(query, terms, heading, body)
        if score >= MIN_CHUNK_SCORE:
            scored.append((score, heading, body))
    scored.sort(key=lambda x: -x[0])
    picked = scored[:max_chunks]
    if not picked:
        # 弱相关：不注入文首散文；显式引用时仅给一行占位
        if allow_empty_stub:
            return [f"### {item.title}\n（未找到与本章强相关的分块）"]
        return []

    blocks: list[str] = []
    used = 0
    for _score, heading, body in picked:
        remain = per_item_budget - used
        if remain <= 40:
            break
        label = f"{item.title} · {heading}" if heading else item.title
        content = body if body else heading
        if len(content) > remain:
            content = content[:remain] + "\n…（摘录已截断）"
        blocks.append(f"### {label}\n{content}")
        used += len(content) + len(label) + 8
    return blocks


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
    """FTS5 召回 + 标题分块打分，返回 Prompt 摘录与命中条目（仅 id/title）。

    mode:
      - none：不召回
      - selected：仅白名单 ID（严格，不 FTS 补召回、无标题占位）
      - auto：所有者可见 ready 资料上 FTS；无强相关时不注入标题清单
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
        return KnowledgeMatchResult(text="", hits=[])

    repo = KnowledgeRepository(db)
    query = f"{chapter_title} {score_query_text or ''}".strip()
    terms = _extract_terms(query)
    files_root = Path(get_settings().FILES_ROOT)

    blocks: list[str] = []
    hit_refs: list[KnowledgeHit] = []
    used = 0
    used_ids: set[str] = set()

    def _append_item(item: KnowledgeItem, *, explicit: bool = False) -> bool:
        nonlocal used
        remain = EXCERPT_TOTAL_BUDGET - used
        if remain <= 80:
            return False
        per = min(EXCERPT_PER_ITEM, remain)
        appended = False
        for block in _best_chunks_for_item(
            item,
            files_root,
            query,
            terms,
            per_item_budget=per,
            allow_empty_stub=explicit,
        ):
            remain = EXCERPT_TOTAL_BUDGET - used
            if remain <= 80:
                return False
            if len(block) > remain:
                block = block[:remain] + "\n…（摘录已截断）"
            blocks.append(block)
            used += len(block)
            appended = True
        if appended and item.id not in used_ids:
            hit_refs.append(KnowledgeHit(id=item.id, title=item.title))
            used_ids.add(item.id)
        return True

    # selected：严格白名单，不走 FTS 语料补充
    if resolved_mode == "selected":
        if whitelist:
            for item in repo.get_by_ids_for_match(list(whitelist), user_id):
                if item.id in used_ids:
                    continue
                if not _append_item(item, explicit=True):
                    break
        if blocks:
            return KnowledgeMatchResult(text="\n\n".join(blocks), hits=hit_refs)
        return KnowledgeMatchResult(text="", hits=[])

    # auto：FTS5 召回 Top M，再按分块精排；无命中不注入标题占位
    fts.ensure_schema(db)
    hits = fts.search(db, query, limit=FTS_RECALL_LIMIT)
    hit_ids = [item_id for item_id, _rank in hits]
    matched = repo.get_by_ids_for_match(hit_ids, user_id)
    fts_added = 0
    for item in matched:
        if item.id in used_ids:
            continue
        if fts_added >= limit:
            break
        if not _append_item(item, explicit=False):
            break
        if item.id in used_ids:
            fts_added += 1

    if blocks:
        return KnowledgeMatchResult(text="\n\n".join(blocks), hits=hit_refs)
    return KnowledgeMatchResult(text="", hits=[])
