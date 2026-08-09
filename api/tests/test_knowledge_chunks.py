"""知识分块与 chunk FTS 单测。"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.chunking import MAX_CHUNK_CHARS, chunk_document
from app.domains.knowledge.matching import resolve_item_body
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
    fts.ensure_chunk_schema(db)
    db.commit()
    return db


def test_chunk_document_atx_and_sliding() -> None:
    long_body = ("验收支文要点。" * 200)
    assert len(long_body) > MAX_CHUNK_CHARS
    md = "\n".join(
        [
            "# 总则",
            "短段。",
            "",
            "## 验收",
            long_body,
        ]
    )
    drafts = chunk_document(md)
    assert drafts
    assert any("验收" in d.heading_path for d in drafts)
    assert all(len(d.body_text) <= MAX_CHUNK_CHARS for d in drafts)
    accept_chunks = [d for d in drafts if "验收" in d.heading_path]
    assert len(accept_chunks) >= 2


def test_chunk_document_titleless_paragraph_windows() -> None:
    para = ("段落甲内容重复填充。" * 80) + "\n\n"
    assert len(para) > MAX_CHUNK_CHARS // 2
    text_body = para * 3 + "尾部独有词TAIL_MARK\n\n收尾。"
    drafts = chunk_document(text_body)
    assert len(drafts) >= 2
    assert any("TAIL_MARK" in d.body_text for d in drafts)


def test_ensure_chunk_schema_idempotent() -> None:
    db = _session()
    try:
        fts.ensure_chunk_schema(db)
        fts.ensure_chunk_schema(db)
        row = db.execute(
            text("SELECT 1 FROM sqlite_master WHERE name='knowledge_chunk_fts'")
        ).fetchone()
        assert row is not None
    finally:
        db.close()


def test_rebuild_item_chunks_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files_root = tmp_path / "files"
    files_root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()

    db = _session()
    try:
        rel = "knowledge/u1/a.md"
        path = files_root / rel
        path.parent.mkdir(parents=True)
        path.write_text("# 标题\n\n正文流水施工组织。", encoding="utf-8")
        item = KnowledgeItem(
            id="c1",
            user_id="u1",
            title="施工资料",
            path=rel,
            status="ready",
            scope="user",
            size=20,
        )
        db.add(item)
        db.commit()

        body = resolve_item_body(files_root, item)
        n1 = chunking.rebuild_item_chunks(db, item, body=body)
        db.commit()
        n2 = chunking.rebuild_item_chunks(db, item, body=body)
        db.commit()
        assert n1 == n2
        assert n1 >= 1
        hits = fts.search_chunks(db, "流水施工", item_ids=["c1"], limit=3)
        assert hits and hits[0][1] == "c1"

        total = chunking.rebuild_all_ready_chunks(db, [item], files_root=files_root)
        db.commit()
        assert total == n1
    finally:
        db.close()
        get_settings.cache_clear()


def test_m34_migration_upgrade_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine as sa_create_engine

    db_path = tmp_path / "m34.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    get_settings.cache_clear()

    api_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(api_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    # 钉到 m34：验证 K2 切片边界（证据表属 m35 / K3）
    command.upgrade(cfg, "m34_knowledge_chunks")
    engine = sa_create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_chunks'"
                )
            ).fetchone()
            is not None
        )
        assert (
            conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_chunk_fts'"
                )
            ).fetchone()
            is not None
        )
        # 证据表属 K3，m34 不得创建
        assert (
            conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master WHERE name='chapter_knowledge_evidence'"
                )
            ).fetchone()
            is None
        )

    get_settings.cache_clear()
