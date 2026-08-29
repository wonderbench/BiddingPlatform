"""m30 仅删除仍持演示口令哈希的同名账号。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, text

_M30_PATH = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "m30_prod_clear_demo_seeds.py"
)


def _load_m30():
    spec = importlib.util.spec_from_file_location("m30_prod_clear_demo_seeds", _M30_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_m30_skips_changed_password_same_username() -> None:
    m30 = _load_m30()
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'worker',
                    is_active INTEGER NOT NULL DEFAULT 1
                )
                """
            )
        )
        conn.execute(
            text(
                "INSERT INTO users (id, username, password_hash, role) VALUES "
                "('d1', 'admin1', :demo, 'admin'), "
                "('r1', 'toubiao1', 'changed-hash', 'worker')"
            ),
            {"demo": m30._DEMO_SEED_PASSWORD_HASH},
        )
        ids, skipped = m30.collect_demo_seed_user_ids(conn)
    assert ids == ["d1"]
    assert skipped == ["toubiao1"]
