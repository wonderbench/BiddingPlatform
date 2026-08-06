"""M2: AI 提供商 / 默认模型 / MinerU 设置表。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m2_settings_ai"
down_revision: Union[str, None] = "m1_users_projects"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_providers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("api_key_enc", sa.String(length=1024), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_providers_user_id", "ai_providers", ["user_id"], unique=False)

    op.create_table(
        "ai_provider_models",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_id", sa.String(length=36), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["provider_id"], ["ai_providers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ai_provider_models_provider_id",
        "ai_provider_models",
        ["provider_id"],
        unique=False,
    )

    op.create_table(
        "user_ai_defaults",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("plan_model_ref", sa.String(length=80), nullable=True),
        sa.Column("write_model_ref", sa.String(length=80), nullable=True),
        sa.Column("rewrite_model_ref", sa.String(length=80), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "mineru_settings",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_enc", sa.String(length=1024), nullable=False),
        sa.Column("model_version", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("mineru_settings")
    op.drop_table("user_ai_defaults")
    op.drop_index("ix_ai_provider_models_provider_id", table_name="ai_provider_models")
    op.drop_table("ai_provider_models")
    op.drop_index("ix_ai_providers_user_id", table_name="ai_providers")
    op.drop_table("ai_providers")
