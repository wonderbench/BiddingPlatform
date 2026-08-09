"""m40：脏重复 chapter_key 经 Alembic upgrade 后可建唯一索引。"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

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


def test_m40_dedupes_duplicate_chapter_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "m40.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    from app.core.config import get_settings

    get_settings.cache_clear()

    cfg = _alembic_config(db_path)
    # 升到 m39（索引已存在）后人工插入重复 key，再升 head 走 m40
    command.upgrade(cfg, "m39_chapter_key_unique_backfill")

    engine = create_engine(f"sqlite:///{db_path}")
    project_id = str(uuid4())
    user_id = str(uuid4())
    dup_key = str(uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, username, password_hash, role, is_active, "
                "must_change_password, token_version, created_at) "
                "VALUES (:id, :u, 'x', 'worker', 1, 0, 0, CURRENT_TIMESTAMP)"
            ),
            {"id": user_id, "u": f"m40_{user_id[:8]}"},
        )
        conn.execute(
            text(
                "INSERT INTO projects (id, title, user_id, current_step, biz_type, "
                "knowledge_mode, created_at, updated_at) "
                "VALUES (:id, 'm40', :uid, 'outline', '道路养护', 'inherit', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": project_id, "uid": user_id},
        )
        # 临时去掉唯一索引以便植入脏数据
        conn.execute(text("DROP INDEX IF EXISTS uq_outline_directions_project_chapter_key"))
        conn.execute(text("DROP INDEX IF EXISTS uq_outline_nodes_l1_project_chapter_key"))
        for i, title in enumerate(("章一", "章二")):
            conn.execute(
                text(
                    "INSERT INTO outline_directions "
                    "(id, project_id, sort, title, content_md, chapter_key) "
                    "VALUES (:id, :pid, :sort, :title, :md, :ck)"
                ),
                {
                    "id": str(uuid4()),
                    "pid": project_id,
                    "sort": i,
                    "title": title,
                    "md": f"{title}方向",
                    "ck": dup_key,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO outline_nodes "
                    "(id, project_id, parent_id, title, level, target_words, sort, "
                    "chapter_key, score_refs_json, write_meta_json, knowledge_mode) "
                    "VALUES (:id, :pid, NULL, :title, 1, 0, :sort, :ck, '[]', '{}', 'inherit')"
                ),
                {
                    "id": str(uuid4()),
                    "pid": project_id,
                    "sort": i,
                    "title": title,
                    "ck": dup_key,
                },
            )

    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        dir_keys = [
            r[0]
            for r in conn.execute(
                text(
                    "SELECT chapter_key FROM outline_directions "
                    "WHERE project_id = :pid ORDER BY sort"
                ),
                {"pid": project_id},
            ).fetchall()
        ]
        l1_keys = [
            r[0]
            for r in conn.execute(
                text(
                    "SELECT chapter_key FROM outline_nodes "
                    "WHERE project_id = :pid AND level = 1 ORDER BY sort"
                ),
                {"pid": project_id},
            ).fetchall()
        ]
        assert len(dir_keys) == 2
        assert len(set(dir_keys)) == 2
        assert len(l1_keys) == 2
        assert len(set(l1_keys)) == 2
        idx = {
            r[1]
            for r in conn.execute(text("PRAGMA index_list('outline_directions')")).fetchall()
        }
        assert "uq_outline_directions_project_chapter_key" in idx

    get_settings.cache_clear()
