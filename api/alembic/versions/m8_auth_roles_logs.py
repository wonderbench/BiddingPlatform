"""M8a: users 角色/username、系统级 MinerU/Provider、行为与用量日志表。

注意：downgrade() 会将 users.phone 改回 NOT NULL。种子账号 phone 为 NULL，
直接 downgrade 会在 batch 重建时约束冲突。若必须回滚，请先删除种子用户
（admin1/admin2/view/toubiao1…toubiao5）或为其补 phone，再执行 downgrade。
数据迁移回滚本身有损，生产环境应优先前进修复而非依赖 downgrade。
"""

from __future__ import annotations

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m8_auth_roles_logs"
down_revision: Union[str, None] = "m7_knowledge"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 预置账号密码 123456（bcrypt）
_SEED_PASSWORD_HASH = "$2b$12$tEoiViRF0BTMKd5kZRb/deUGo/.xAeaoFCYiuxZ..tgGJdYLCUpki"

_SEED_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("admin1", "admin", "管理员1"),
    ("admin2", "admin", "管理员2"),
    ("view", "viewer", "观察员"),
    ("toubiao1", "worker", "投标1"),
    ("toubiao2", "worker", "投标2"),
    ("toubiao3", "worker", "投标3"),
    ("toubiao4", "worker", "投标4"),
    ("toubiao5", "worker", "投标5"),
)


def _upsert_seed_users(conn: sa.Connection) -> None:
    for username, role, nickname in _SEED_ACCOUNTS:
        row = conn.execute(
            sa.text("SELECT id FROM users WHERE username = :username"),
            {"username": username},
        ).fetchone()
        if row is None:
            conn.execute(
                sa.text(
                    """
                    INSERT INTO users (
                        id, username, phone, password_hash, nickname, role,
                        avatar_url, created_at, updated_at
                    ) VALUES (
                        :id, :username, NULL, :password_hash, :nickname, :role,
                        NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                    )
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "username": username,
                    "password_hash": _SEED_PASSWORD_HASH,
                    "nickname": nickname,
                    "role": role,
                },
            )
        else:
            conn.execute(
                sa.text(
                    """
                    UPDATE users SET
                        password_hash = :password_hash,
                        nickname = :nickname,
                        role = :role,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE username = :username
                    """
                ),
                {
                    "username": username,
                    "password_hash": _SEED_PASSWORD_HASH,
                    "nickname": nickname,
                    "role": role,
                },
            )


def upgrade() -> None:
    conn = op.get_bind()

    # 1. batch 重建 users：username/role/avatar/updated_at；phone 改可空
    with op.batch_alter_table("users", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("username", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("role", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("avatar_url", sa.String(length=512), nullable=True))
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=True,
            )
        )
        batch_op.alter_column("phone", existing_type=sa.String(length=20), nullable=True)

    conn.execute(
        sa.text(
            """
            UPDATE users SET
                username = 'user_' || substr(id, 1, 8),
                role = 'worker',
                updated_at = COALESCE(updated_at, created_at)
            WHERE username IS NULL
            """
        )
    )

    with op.batch_alter_table("users", recreate="always") as batch_op:
        batch_op.alter_column("username", existing_type=sa.String(length=32), nullable=False)
        batch_op.alter_column("role", existing_type=sa.String(length=16), nullable=False)
        batch_op.create_index("ix_users_username", ["username"], unique=True)
        batch_op.create_index("ix_users_role", ["role"], unique=False)

    _upsert_seed_users(conn)

    # 4. ai_providers.user_id 可空；最早启用的行提升为 system（user_id=NULL）
    # 其余 per-user 行保留，便于开发库对照；运行时优先读 system 行。
    with op.batch_alter_table("ai_providers", recreate="always") as batch_op:
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )

    promoted = conn.execute(
        sa.text(
            """
            SELECT id FROM ai_providers
            WHERE enabled = 1
            ORDER BY created_at ASC
            LIMIT 1
            """
        )
    ).fetchone()
    if promoted is not None:
        conn.execute(
            sa.text("UPDATE ai_providers SET user_id = NULL WHERE id = :id"),
            {"id": promoted[0]},
        )

    # 5. mineru_settings：PK 改为 id='system'
    mineru_row = conn.execute(
        sa.text(
            "SELECT token_enc, model_version FROM mineru_settings ORDER BY user_id LIMIT 1"
        )
    ).fetchone()

    op.create_table(
        "mineru_settings_new",
        sa.Column("id", sa.String(length=16), nullable=False),
        sa.Column("token_enc", sa.String(length=1024), nullable=False),
        sa.Column("model_version", sa.String(length=32), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    if mineru_row is not None:
        conn.execute(
            sa.text(
                """
                INSERT INTO mineru_settings_new (id, token_enc, model_version, updated_by, updated_at)
                VALUES ('system', :token_enc, :model_version, NULL, CURRENT_TIMESTAMP)
                """
            ),
            {"token_enc": mineru_row[0], "model_version": mineru_row[1]},
        )

    op.drop_table("mineru_settings")
    op.rename_table("mineru_settings_new", "mineru_settings")

    # 6. activity_logs / usage_logs
    op.create_table(
        "activity_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("actor_username", sa.String(length=32), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=True),
        sa.Column("resource_id", sa.String(length=36), nullable=True),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("summary", sa.String(length=256), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=True),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_activity_logs_actor_user_id", "activity_logs", ["actor_user_id"])
    op.create_index("ix_activity_logs_action", "activity_logs", ["action"])
    op.create_index("ix_activity_logs_resource_id", "activity_logs", ["resource_id"])
    op.create_index("ix_activity_logs_created_at", "activity_logs", ["created_at"])

    op.create_table(
        "usage_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("username", sa.String(length=32), nullable=True),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_usage_logs_user_id", "usage_logs", ["user_id"])
    op.create_index("ix_usage_logs_project_id", "usage_logs", ["project_id"])
    op.create_index("ix_usage_logs_job_id", "usage_logs", ["job_id"])
    op.create_index("ix_usage_logs_operation", "usage_logs", ["operation"])
    op.create_index("ix_usage_logs_created_at", "usage_logs", ["created_at"])


def downgrade() -> None:
    # 有损回滚：种子账号 phone=NULL，改回 NOT NULL 前须先删种子或补 phone（见模块 docstring）
    op.drop_index("ix_usage_logs_created_at", table_name="usage_logs")
    op.drop_index("ix_usage_logs_operation", table_name="usage_logs")
    op.drop_index("ix_usage_logs_job_id", table_name="usage_logs")
    op.drop_index("ix_usage_logs_project_id", table_name="usage_logs")
    op.drop_index("ix_usage_logs_user_id", table_name="usage_logs")
    op.drop_table("usage_logs")

    op.drop_index("ix_activity_logs_created_at", table_name="activity_logs")
    op.drop_index("ix_activity_logs_resource_id", table_name="activity_logs")
    op.drop_index("ix_activity_logs_action", table_name="activity_logs")
    op.drop_index("ix_activity_logs_actor_user_id", table_name="activity_logs")
    op.drop_table("activity_logs")

    conn = op.get_bind()
    mineru_row = conn.execute(
        sa.text("SELECT token_enc, model_version FROM mineru_settings WHERE id = 'system'")
    ).fetchone()

    op.create_table(
        "mineru_settings_old",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_enc", sa.String(length=1024), nullable=False),
        sa.Column("model_version", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    if mineru_row is not None:
        admin_row = conn.execute(
            sa.text("SELECT id FROM users WHERE role = 'admin' ORDER BY username LIMIT 1")
        ).fetchone()
        if admin_row is not None:
            conn.execute(
                sa.text(
                    """
                    INSERT INTO mineru_settings_old (user_id, token_enc, model_version)
                    VALUES (:user_id, :token_enc, :model_version)
                    """
                ),
                {
                    "user_id": admin_row[0],
                    "token_enc": mineru_row[0],
                    "model_version": mineru_row[1],
                },
            )

    op.drop_table("mineru_settings")
    op.rename_table("mineru_settings_old", "mineru_settings")

    with op.batch_alter_table("ai_providers", recreate="always") as batch_op:
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )

    with op.batch_alter_table("users", recreate="always") as batch_op:
        batch_op.drop_index("ix_users_role")
        batch_op.drop_index("ix_users_username")
        batch_op.drop_column("updated_at")
        batch_op.drop_column("avatar_url")
        batch_op.drop_column("role")
        batch_op.drop_column("username")
        batch_op.alter_column("phone", existing_type=sa.String(length=20), nullable=False)
