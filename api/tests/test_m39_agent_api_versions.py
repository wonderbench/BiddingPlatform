"""m39: 解析与目录 revision 的迁移可从上一版本升级。"""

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


def test_m39_upgrade_adds_parse_and_outline_revisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "m39.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    from app.core.config import get_settings

    get_settings.cache_clear()
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "m40_chapter_key_dedupe_safe")
    command.upgrade(cfg, "m39_agent_api_versions")

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        project_columns = {row[1] for row in conn.execute(text("PRAGMA table_info('projects')"))}
        parse_columns = {row[1] for row in conn.execute(text("PRAGMA table_info('parse_results')"))}
    assert "outline_revision" in project_columns
    assert "revision" in parse_columns
    get_settings.cache_clear()


def test_m41_upgrade_adds_project_integration_tokens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "m41.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    from app.core.config import get_settings

    get_settings.cache_clear()
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "m41_integration_tokens")

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        columns = {
            row[1] for row in conn.execute(text("PRAGMA table_info('integration_tokens')"))
        }
        indexes = {
            row[1] for row in conn.execute(text("PRAGMA index_list('integration_tokens')"))
        }
    assert {"project_id", "user_id", "token_hash", "scopes_json", "expires_at"} <= columns
    assert "ix_integration_tokens_project_id" in indexes
    get_settings.cache_clear()
