"""知识库 FTS5 trigram 索引与检索单测。"""

from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.knowledge import fts
from app.domains.knowledge.models import KnowledgeItem
from app.models import Base
import app.domains.auth.models  # noqa: F401
import app.domains.knowledge.models  # noqa: F401


def _session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    fts.ensure_schema(db)
    db.commit()
    return db


def test_fts_trigram_hit_and_bm25_order() -> None:
    db = _session()
    try:
        fts.upsert_item(
            db,
            "a1",
            "公路养护工程质量验收规范",
            "验收 养护",
            "本章规定质量验收的程序与标准，验收合格后方可交付。",
        )
        fts.upsert_item(
            db,
            "a2",
            "财务审计报告模板",
            None,
            "审计范围与会计科目说明。",
        )
        db.commit()

        hits = fts.search(db, "质量验收标准", limit=5)
        assert hits, "trigram 应对中文查询命中"
        ids = [item_id for item_id, _ in hits]
        assert "a1" in ids
        assert ids[0] == "a1"
        # bm25：更相关条目排序更前（数值更小）
        by_id = {item_id: rank for item_id, rank in hits}
        assert by_id["a1"] <= by_id.get("a2", 0) or "a2" not in by_id

        q = fts.build_fts_query("质量保证措施 验收")
        assert "质量保证" in q or "质量保证措施" in q
        assert " OR " in q
    finally:
        db.close()


def test_fts_ensure_schema_idempotent() -> None:
    db = _session()
    try:
        fts.ensure_schema(db)
        fts.ensure_schema(db)
        fts.ensure_chunk_schema(db)
        fts.ensure_chunk_schema(db)
        row = db.execute(
            text("SELECT 1 FROM sqlite_master WHERE name='knowledge_fts'")
        ).fetchone()
        assert row is not None
        crow = db.execute(
            text("SELECT 1 FROM sqlite_master WHERE name='knowledge_chunk_fts'")
        ).fetchone()
        assert crow is not None
    finally:
        db.close()


def test_rebuild_all_indexes_items() -> None:
    db = _session()
    try:
        item = KnowledgeItem(
            id="r1",
            user_id=None,
            title="施工组织设计",
            path="knowledge/_system/x.md",
            status="ready",
            scope="system",
            keywords="施工",
        )
        db.add(item)
        db.commit()

        n = fts.rebuild_all(
            db,
            [item],
            resolve_body=lambda _it: "流水施工与工期安排",
        )
        db.commit()
        assert n == 1
        hits = fts.search(db, "流水施工", limit=3)
        assert hits and hits[0][0] == "r1"
    finally:
        db.close()
