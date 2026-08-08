"""Gate F0-1：生产清除演示种子后 assert 可通过；开发可回种。"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.core.schema_revision import (
    DEMO_SEED_USERNAMES,
    assert_no_demo_seed_users,
    ensure_demo_seed_users,
)


def _seed_demo_users(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE users (
                    id VARCHAR(36) PRIMARY KEY,
                    username VARCHAR(32) NOT NULL UNIQUE,
                    phone VARCHAR(20),
                    password_hash VARCHAR(255) NOT NULL,
                    nickname VARCHAR(64),
                    role VARCHAR(16) NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    must_change_password BOOLEAN NOT NULL DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        for i, username in enumerate(sorted(DEMO_SEED_USERNAMES)):
            conn.execute(
                text(
                    """
                    INSERT INTO users (
                        id, username, phone, password_hash, nickname, role,
                        is_active, must_change_password
                    ) VALUES (
                        :id, :username, NULL, 'x', :nickname, 'worker', 1, 1
                    )
                    """
                ),
                {"id": f"demo-{i}", "username": username, "nickname": username},
            )


def test_clear_demo_seeds_then_prod_assert_passes(tmp_path: Path) -> None:
    db_path = tmp_path / "f0_1.db"
    engine = create_engine(f"sqlite:///{db_path}")
    _seed_demo_users(engine)

    # 模拟 m30：删除演示用户名
    names = sorted(DEMO_SEED_USERNAMES)
    placeholders = ", ".join(f":u{i}" for i in range(len(names)))
    params = {f"u{i}": n for i, n in enumerate(names)}
    with engine.begin() as conn:
        conn.execute(
            text(f"DELETE FROM users WHERE username IN ({placeholders})"),
            params,
        )

    assert_no_demo_seed_users(engine, app_env="prod", allow_demo_seeds=False)

    ensure_demo_seed_users(engine, app_env="dev", allow_demo_seeds=False)
    with engine.connect() as conn:
        count = conn.execute(
            text(f"SELECT COUNT(*) FROM users WHERE username IN ({placeholders})"),
            params,
        ).scalar_one()
    assert count == len(DEMO_SEED_USERNAMES)

    with pytest.raises(RuntimeError, match="演示种子账号"):
        assert_no_demo_seed_users(engine, app_env="prod", allow_demo_seeds=False)
