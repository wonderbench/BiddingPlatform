"""知识入库预分块：Markdown ATX / 无标题段落滑窗；可重复重建派生数据。

重建命令（在 api/ 目录，幂等，不写入 Alembic）：
  uv run python scripts/rebuild_knowledge_chunks.py

写作召回依赖本模块落库的 knowledge_chunks + knowledge_chunk_fts；
条目 ready / 解析成功 / enrich / 文本上传 / seed / reparse 后应调用 rebuild_item_chunks。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.knowledge import fts
from app.domains.knowledge.models import KnowledgeChunk, KnowledgeItem

# 单块正文上限（同时作为滑窗宽度）；与摘录预算同量级，避免撑爆 Prompt
MAX_CHUNK_CHARS = 1200
WINDOW_OVERLAP = 200
# 极短尾巴并入上一窗，减少碎片
MIN_TAIL_CHARS = 80

_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_BLANK_SPLIT = re.compile(r"\n\s*\n+")


@dataclass(frozen=True)
class DraftChunk:
    heading_path: str
    body_text: str
    start_offset: int | None
    end_offset: int | None
    content_hash: str


def _hash_body(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_atx_sections(md: str) -> list[tuple[str, str, int, int]]:
    """按 ATX 标题切段，返回 (heading_path, body, start_offset, end_offset)。"""
    matches = list(_ATX_HEADING.finditer(md))
    if not matches:
        body = md.strip()
        if not body:
            return []
        start = md.find(body)
        end = start + len(body) if start >= 0 else len(md)
        return [("", body, max(start, 0), end)]

    sections: list[tuple[str, str, int, int]] = []
    preface = md[: matches[0].start()].strip()
    if preface:
        start = md.find(preface)
        sections.append(("", preface, max(start, 0), max(start, 0) + len(preface)))

    stack: list[tuple[int, str]] = []
    for i, match in enumerate(matches):
        level = len(match.group(1))
        title = match.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        heading_path = " > ".join(t for _lv, t in stack)
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(md)
        body = md[start:end].strip()
        body_start = start + (md[start:end].find(body) if body else 0)
        body_end = body_start + len(body) if body else start
        sections.append((heading_path, body if body else title, body_start, body_end))
    return sections


def _sliding_windows(
    text: str,
    *,
    base_offset: int,
    heading_path: str,
) -> list[DraftChunk]:
    """超长段按定长滑窗；短段直接成块。"""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= MAX_CHUNK_CHARS:
        return [
            DraftChunk(
                heading_path=heading_path,
                body_text=cleaned,
                start_offset=base_offset,
                end_offset=base_offset + len(cleaned),
                content_hash=_hash_body(cleaned),
            )
        ]

    step = max(MAX_CHUNK_CHARS - WINDOW_OVERLAP, 1)
    drafts: list[DraftChunk] = []
    pos = 0
    length = len(cleaned)
    while pos < length:
        end = min(pos + MAX_CHUNK_CHARS, length)
        # 尾巴过短则并入当前窗
        if length - end < MIN_TAIL_CHARS:
            end = length
        piece = cleaned[pos:end].strip()
        if piece:
            abs_start = base_offset + pos
            drafts.append(
                DraftChunk(
                    heading_path=heading_path,
                    body_text=piece,
                    start_offset=abs_start,
                    end_offset=abs_start + len(piece),
                    content_hash=_hash_body(piece),
                )
            )
        if end >= length:
            break
        pos += step
    return drafts


def _paragraph_windows(text: str, *, base_offset: int = 0) -> list[DraftChunk]:
    """无标题正文：按空行段落聚合，超长再滑窗。"""
    cleaned = text.strip()
    if not cleaned:
        return []
    parts = [p.strip() for p in _BLANK_SPLIT.split(cleaned) if p.strip()]
    if not parts:
        return _sliding_windows(cleaned, base_offset=base_offset, heading_path="")

    drafts: list[DraftChunk] = []
    buf: list[str] = []
    buf_len = 0
    # 近似偏移：在 cleaned 内查找段落
    cursor = 0

    def _flush() -> None:
        nonlocal buf, buf_len
        if not buf:
            return
        joined = "\n\n".join(buf)
        # 相对 cleaned 的起点
        rel = cleaned.find(buf[0], max(cursor - buf_len - 8, 0))
        start = base_offset + (rel if rel >= 0 else 0)
        drafts.extend(_sliding_windows(joined, base_offset=start, heading_path=""))
        buf = []
        buf_len = 0

    for para in parts:
        para_len = len(para)
        if buf and buf_len + para_len + 2 > MAX_CHUNK_CHARS:
            _flush()
            cursor = cleaned.find(para, cursor)
            if cursor < 0:
                cursor = 0
        if not buf:
            found = cleaned.find(para, cursor)
            cursor = found if found >= 0 else cursor
        if para_len > MAX_CHUNK_CHARS and not buf:
            start = base_offset + max(cleaned.find(para, cursor), 0)
            drafts.extend(_sliding_windows(para, base_offset=start, heading_path=""))
            cursor = cleaned.find(para, cursor)
            if cursor >= 0:
                cursor += para_len
            continue
        buf.append(para)
        buf_len += para_len + (2 if buf_len else 0)
    _flush()
    return drafts


def chunk_document(text: str) -> list[DraftChunk]:
    """将 Markdown/纯文本切为可索引块（派生数据，可重建）。"""
    if not text or not text.strip():
        return []
    # 有 ATX 标题：按标题路径分块；无标题：段落+滑窗
    if _ATX_HEADING.search(text):
        drafts: list[DraftChunk] = []
        for heading_path, body, start, _end in _split_atx_sections(text):
            if not body.strip():
                continue
            drafts.extend(
                _sliding_windows(body, base_offset=start, heading_path=heading_path)
            )
        return drafts
    return _paragraph_windows(text)


def rebuild_item_chunks(
    db: Session,
    item: KnowledgeItem,
    *,
    body: str | None = None,
    files_root: Path | None = None,
) -> int:
    """删除旧块并重建某条目的 chunks + chunk FTS；返回块数。"""
    fts.ensure_chunk_schema(db)
    text = body
    if text is None:
        if files_root is None:
            raise ValueError("rebuild_item_chunks 需要 body 或 files_root")
        # 延迟导入，避免与 matching 循环依赖
        from app.domains.knowledge.matching import resolve_item_body

        text = resolve_item_body(files_root, item)

    fts.delete_chunks_for_item(db, item.id)
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.knowledge_item_id == item.id))

    drafts = chunk_document(text or "")
    for idx, draft in enumerate(drafts):
        chunk_id = str(uuid4())
        db.add(
            KnowledgeChunk(
                id=chunk_id,
                knowledge_item_id=item.id,
                heading_path=(draft.heading_path or "")[:512],
                chunk_index=idx,
                start_offset=draft.start_offset,
                end_offset=draft.end_offset,
                content_hash=draft.content_hash,
                body_text=draft.body_text,
            )
        )
        fts.upsert_chunk(
            db,
            chunk_id=chunk_id,
            item_id=item.id,
            heading=draft.heading_path,
            body=draft.body_text,
        )
    db.flush()
    return len(drafts)


def delete_item_chunks(db: Session, item_id: str) -> None:
    fts.ensure_chunk_schema(db)
    fts.delete_chunks_for_item(db, item_id)
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.knowledge_item_id == item_id))


def rebuild_all_ready_chunks(
    db: Session,
    items: list[KnowledgeItem],
    *,
    files_root: Path,
) -> int:
    """重建一批 ready 条目的分块；幂等。返回总块数。"""
    from app.domains.knowledge.matching import resolve_item_body

    fts.ensure_chunk_schema(db)
    total = 0
    for item in items:
        body = resolve_item_body(files_root, item)
        total += rebuild_item_chunks(db, item, body=body)
    return total


def list_chunks_for_items(db: Session, item_ids: list[str]) -> list[KnowledgeChunk]:
    if not item_ids:
        return []
    stmt = (
        select(KnowledgeChunk)
        .where(KnowledgeChunk.knowledge_item_id.in_(item_ids))
        .order_by(KnowledgeChunk.knowledge_item_id, KnowledgeChunk.chunk_index)
    )
    return list(db.scalars(stmt).all())


def list_chunks_by_ids(db: Session, chunk_ids: list[str]) -> list[KnowledgeChunk]:
    """按传入 chunk_ids 顺序稳定返回（去重后仍保序）。"""
    if not chunk_ids:
        return []
    # 保序去重，避免 IN 查询打乱 FTS 召回顺序
    ordered_ids: list[str] = list(dict.fromkeys(chunk_ids))
    stmt = select(KnowledgeChunk).where(KnowledgeChunk.id.in_(ordered_ids))
    by_id = {c.id: c for c in db.scalars(stmt).all()}
    return [by_id[cid] for cid in ordered_ids if cid in by_id]


def index_item_text(
    db: Session,
    item: KnowledgeItem,
    *,
    body: str,
) -> None:
    """条目级 FTS + chunk 双写（过渡期列表仍用 item FTS）。"""
    fts.ensure_schema(db)
    fts.upsert_item(db, item.id, item.title, item.keywords, body)
    rebuild_item_chunks(db, item, body=body)
