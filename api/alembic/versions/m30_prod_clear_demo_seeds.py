"""m30: 清除历史 m8 演示种子账号，解除生产 lifespan 死锁。

不改 m8/m19 历史；生产 upgrade 后库中不再残留 DEMO_SEED_USERNAMES。
开发环境由启动路径 ensure_demo_seed_users 按需回种。

删除前校验 password_hash 仍为演示种子哈希：同名已改密账号视为业务用户，不删。
已执行过旧版 m30 的环境不会重跑本文件；须核对照备份。
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m30_prod_clear_demo_seeds"
down_revision: Union[str, None] = "m29_gate_e_admin"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 与 schema_revision.DEMO_SEED_USERNAMES / m8 一致
_DEMO_USERNAMES: tuple[str, ...] = (
    "admin1",
    "admin2",
    "view",
    "toubiao1",
    "toubiao2",
    "toubiao3",
    "toubiao4",
    "toubiao5",
)
# 演示种子口令 123456 的 bcrypt；仅删除仍使用该哈希的同名账号，避免误删已改密的真实用户
_DEMO_SEED_PASSWORD_HASH = "$2b$12$tEoiViRF0BTMKd5kZRb/deUGo/.xAeaoFCYiuxZ..tgGJdYLCUpki"


def collect_demo_seed_user_ids(conn) -> tuple[list[str], list[str]]:
    """返回 (仍为演示口令的用户 id, 同名已改密用户名)。"""
    placeholders = ", ".join(f":u{i}" for i in range(len(_DEMO_USERNAMES)))
    params = {f"u{i}": n for i, n in enumerate(_DEMO_USERNAMES)}
    rows = conn.execute(
        sa.text(
            f"SELECT id, username, password_hash FROM users WHERE username IN ({placeholders})"
        ),
        params,
    ).fetchall()
    demo_ids = [str(r[0]) for r in rows if str(r[2] or "") == _DEMO_SEED_PASSWORD_HASH]
    skipped = [str(r[1]) for r in rows if str(r[2] or "") != _DEMO_SEED_PASSWORD_HASH]
    return demo_ids, skipped


def upgrade() -> None:
    conn = op.get_bind()
    # 迁移连接默认未必开 FK；开启后 CASCADE/SET NULL 才能随用户删除生效
    conn.execute(sa.text("PRAGMA foreign_keys=ON"))

    ids, skipped = collect_demo_seed_user_ids(conn)
    if skipped:
        print(f"m30 skip non-demo usernames: {', '.join(skipped)}")
    if not ids:
        return
    id_ph = ", ".join(f":id{i}" for i in range(len(ids)))
    id_params = {f"id{i}": uid for i, uid in enumerate(ids)}

    # 先处理 SET NULL 侧引用，避免个别历史约束未声明 ondelete 时阻塞删除
    for table, column in (
        ("activity_logs", "actor_user_id"),
        ("usage_logs", "user_id"),
        ("jobs", "user_id"),
        ("mineru_settings", "updated_by"),
    ):
        exists = conn.execute(
            sa.text(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=:t LIMIT 1"
            ),
            {"t": table},
        ).fetchone()
        if exists is None:
            continue
        conn.execute(
            sa.text(f"UPDATE {table} SET {column} = NULL WHERE {column} IN ({id_ph})"),
            id_params,
        )

    conn.execute(
        sa.text(f"DELETE FROM users WHERE id IN ({id_ph})"),
        id_params,
    )


def downgrade() -> None:
    # 有意不回种：演示账号仅由开发 lifespan 回种，避免生产回滚再次引入弱口令
    pass
