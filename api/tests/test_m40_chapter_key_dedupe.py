"""m38 脏重复 chapter_key → upgrade head 可达，且方向/L1 一一对应。"""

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


def test_m38_dirty_duplicate_keys_upgrade_head_pairs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "m38_dirty.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    from app.core.config import get_settings

    get_settings.cache_clear()

    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "m38_outline_write_lock_chapter_key")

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
            {"id": user_id, "u": f"m38_{user_id[:8]}"},
        )
        conn.execute(
            text(
                "INSERT INTO projects (id, title, user_id, current_step, biz_type, "
                "knowledge_mode, created_at, updated_at) "
                "VALUES (:id, 'm38', :uid, 'outline', '道路养护', 'inherit', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": project_id, "uid": user_id},
        )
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
                    "ck": dup_key,  # 故意重复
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
                    "ck": dup_key,  # 故意重复
                },
            )

    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        dirs = conn.execute(
            text(
                "SELECT sort, title, chapter_key FROM outline_directions "
                "WHERE project_id = :pid ORDER BY sort"
            ),
            {"pid": project_id},
        ).fetchall()
        l1 = conn.execute(
            text(
                "SELECT sort, title, chapter_key FROM outline_nodes "
                "WHERE project_id = :pid AND level = 1 ORDER BY sort"
            ),
            {"pid": project_id},
        ).fetchall()
        assert len(dirs) == 2 and len(l1) == 2
        assert len({d.chapter_key for d in dirs}) == 2
        assert len({n.chapter_key for n in l1}) == 2
        # 同 sort/title 两端 key 一致
        for d, n in zip(dirs, l1):
            assert d.title == n.title
            assert d.chapter_key == n.chapter_key
        idx = {
            r[1]
            for r in conn.execute(text("PRAGMA index_list('outline_directions')")).fetchall()
        }
        assert "uq_outline_directions_project_chapter_key" in idx

    get_settings.cache_clear()
