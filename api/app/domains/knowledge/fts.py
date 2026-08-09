"""知识库 SQLite FTS5（trigram）索引与检索。"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

_FTS_CREATE = """
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    item_id UNINDEXED,
    title,
    keywords,
    body,
    tokenize='trigram'
)
"""

_CJK_RE = re.compile(r"[\u4e00-\u9fff]{3,}")
_ALNUM_RE = re.compile(r"[A-Za-z0-9_]{3,}")
_MAX_TERMS = 12


def _execute(db: Session | Connection, sql: str, params: dict | None = None):
    if isinstance(db, Session):
        return db.execute(text(sql), params or {})
    return db.execute(text(sql), params or {})


def ensure_schema(db: Session | Connection) -> None:
    """确保 FTS 虚表存在（create_all 不会创建虚表）。"""
    _execute(db, _FTS_CREATE)


def upsert_item(
    db: Session | Connection,
    item_id: str,
    title: str | None,
    keywords: str | None,
    body: str | None,
) -> None:
    _execute(db, "DELETE FROM knowledge_fts WHERE item_id = :id", {"id": item_id})
    _execute(
        db,
        """
        INSERT INTO knowledge_fts(item_id, title, keywords, body)
        VALUES (:id, :title, :keywords, :body)
        """,
        {
            "id": item_id,
            "title": title or "",
            "keywords": keywords or "",
            "body": body or "",
        },
    )


def delete_item(db: Session | Connection, item_id: str) -> None:
    _execute(db, "DELETE FROM knowledge_fts WHERE item_id = :id", {"id": item_id})


def build_fts_query(text_in: str, *, max_terms: int = _MAX_TERMS) -> str:
    """从文本提取 CJK≥3 / 字母数字≥3 词，转义后 OR 连接。

    长中文串额外切滑动三字窗，便于 trigram 命中标题中的子串。
    """
    if not text_in or not text_in.strip():
        return ""
    terms: list[str] = []
    seen: set[str] = set()

    def _add(term: str) -> bool:
        if term in seen:
            return len(terms) >= max_terms
        seen.add(term)
        terms.append(term)
        return len(terms) >= max_terms

    for match in _CJK_RE.finditer(text_in):
        run = match.group(0)
        if _add(run):
            break
        if len(run) > 3:
            for i in range(len(run) - 2):
                if _add(run[i : i + 3]):
                    break
        if len(terms) >= max_terms:
            break
    if len(terms) < max_terms:
        for match in _ALNUM_RE.finditer(text_in):
            if _add(match.group(0).lower()):
                break
    if not terms:
        return ""
    return " OR ".join(_escape_fts_term(t) for t in terms)


def _escape_fts_term(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def search(
    db: Session | Connection,
    query: str,
    *,
    limit: int = 8,
) -> list[tuple[str, float]]:
    """按 FTS5 MATCH 召回，返回 (item_id, bm25)；bm25 越小越相关。"""
    fts_q = build_fts_query(query) if query else ""
    if not fts_q:
        return []
    rows = _execute(
        db,
        """
        SELECT item_id, bm25(knowledge_fts) AS rank
        FROM knowledge_fts
        WHERE knowledge_fts MATCH :q
        ORDER BY rank
        LIMIT :limit
        """,
        {"q": fts_q, "limit": limit},
    ).fetchall()
    return [(str(r[0]), float(r[1])) for r in rows]


def rebuild_all(
    db: Session | Connection,
    items: Iterable[Any],
    *,
    resolve_body: Callable[[Any], str],
) -> int:
    """清空并按条目全集重建 FTS；resolve_body 负责读 md/正文。"""
    ensure_schema(db)
    _execute(db, "DELETE FROM knowledge_fts")
    count = 0
    for item in items:
        body = resolve_body(item) or ""
        upsert_item(
            db,
            item.id,
            getattr(item, "title", None),
            getattr(item, "keywords", None),
            body,
        )
        count += 1
    return count


# --- chunk 级 FTS（写作召回）；item 级 FTS 仍用于列表检索过渡期 ---

_CHUNK_FTS_CREATE = """
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_chunk_fts USING fts5(
    chunk_id UNINDEXED,
    item_id UNINDEXED,
    heading,
    body,
    tokenize='trigram'
)
"""


def ensure_chunk_schema(db: Session | Connection) -> None:
    """确保 chunk FTS 虚表存在。"""
    _execute(db, _CHUNK_FTS_CREATE)


def upsert_chunk(
    db: Session | Connection,
    *,
    chunk_id: str,
    item_id: str,
    heading: str | None,
    body: str | None,
) -> None:
    _execute(db, "DELETE FROM knowledge_chunk_fts WHERE chunk_id = :id", {"id": chunk_id})
    _execute(
        db,
        """
        INSERT INTO knowledge_chunk_fts(chunk_id, item_id, heading, body)
        VALUES (:chunk_id, :item_id, :heading, :body)
        """,
        {
            "chunk_id": chunk_id,
            "item_id": item_id,
            "heading": heading or "",
            "body": body or "",
        },
    )


def delete_chunks_for_item(db: Session | Connection, item_id: str) -> None:
    _execute(db, "DELETE FROM knowledge_chunk_fts WHERE item_id = :id", {"id": item_id})


def search_chunks(
    db: Session | Connection,
    query: str,
    *,
    item_ids: list[str] | None = None,
    limit: int = 24,
) -> list[tuple[str, str, float]]:
    """chunk FTS 召回，返回 (chunk_id, item_id, bm25)；可限定 item_id 集合。"""
    fts_q = build_fts_query(query) if query else ""
    if not fts_q:
        return []
    if item_ids is not None and not item_ids:
        return []

    if item_ids is None:
        rows = _execute(
            db,
            """
            SELECT chunk_id, item_id, bm25(knowledge_chunk_fts) AS rank
            FROM knowledge_chunk_fts
            WHERE knowledge_chunk_fts MATCH :q
            ORDER BY rank
            LIMIT :limit
            """,
            {"q": fts_q, "limit": limit},
        ).fetchall()
    else:
        # SQLite 绑定 IN 列表：逐项占位
        placeholders = ", ".join(f":i{n}" for n in range(len(item_ids)))
        params: dict[str, Any] = {"q": fts_q, "limit": limit}
        for n, iid in enumerate(item_ids):
            params[f"i{n}"] = iid
        rows = _execute(
            db,
            f"""
            SELECT chunk_id, item_id, bm25(knowledge_chunk_fts) AS rank
            FROM knowledge_chunk_fts
            WHERE knowledge_chunk_fts MATCH :q
              AND item_id IN ({placeholders})
            ORDER BY rank
            LIMIT :limit
            """,
            params,
        ).fetchall()
    return [(str(r[0]), str(r[1]), float(r[2])) for r in rows]
