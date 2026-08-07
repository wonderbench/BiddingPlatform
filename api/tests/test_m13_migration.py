"""M13a：knowledge_items 扩展字段与 FTS5 迁移往返。"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text


def _alembic_config(db_path: Path) -> Config:
    api_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(api_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def test_m13_migration_upgrade_downgrade_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "m13.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    from app.core.config import get_settings

    get_settings.cache_clear()

    cfg = _alembic_config(db_path)
    # alembic env 从 get_settings 读 URL
    command.upgrade(cfg, "head")

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(knowledge_items)")).fetchall()
        }
        for name in ("scope", "keywords", "summary", "parsed_md_path", "content_hash"):
            assert name in cols

        proj_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(projects)")).fetchall()
        }
        assert "knowledge_ids_json" in proj_cols

        fts = conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_fts'")
        ).fetchone()
        assert fts is not None

        conn.execute(
            text(
                """
                INSERT INTO knowledge_fts(item_id, title, keywords, body)
                VALUES ('t1', '质量保证措施', '验收', '养护工程质量验收细则')
                """
            )
        )
        conn.commit()
        hit = conn.execute(
            text(
                """
                SELECT item_id FROM knowledge_fts
                WHERE knowledge_fts MATCH '"质量保证"'
                """
            )
        ).fetchone()
        assert hit is not None and hit[0] == "t1"

    command.downgrade(cfg, "m12_audit_llm")
    with engine.connect() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(knowledge_items)")).fetchall()
        }
        assert "scope" not in cols
        assert "content_hash" not in cols
        gone = conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE name='knowledge_fts'")
        ).fetchone()
        assert gone is None

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(knowledge_items)")).fetchall()
        }
        assert "scope" in cols
        assert (
            conn.execute(
                text("SELECT 1 FROM sqlite_master WHERE name='knowledge_fts'")
            ).fetchone()
            is not None
        )

    get_settings.cache_clear()
