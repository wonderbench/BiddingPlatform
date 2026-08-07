"""M13a: knowledge_items 扩展字段 + FTS5 trigram 全文表。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m13_knowledge_fts"
down_revision: Union[str, None] = "m12_audit_llm"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_items", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column("scope", sa.String(length=16), nullable=False, server_default="user")
        )
        batch_op.add_column(sa.Column("keywords", sa.String(length=512), nullable=True))
        batch_op.add_column(sa.Column("summary", sa.String(length=512), nullable=True))
        batch_op.add_column(sa.Column("parsed_md_path", sa.String(length=1024), nullable=True))
        batch_op.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )

    op.execute(sa.text("UPDATE knowledge_items SET scope = 'user' WHERE scope IS NULL OR scope = ''"))

    op.execute(
        sa.text(
            """
            CREATE VIRTUAL TABLE knowledge_fts USING fts5(
                item_id UNINDEXED,
                title,
                keywords,
                body,
                tokenize='trigram'
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS knowledge_fts"))
    # 系统行 user_id 为空，须先删再恢复 NOT NULL
    op.execute(
        sa.text(
            "DELETE FROM knowledge_items WHERE scope = 'system' OR user_id IS NULL"
        )
    )
    with op.batch_alter_table("knowledge_items", recreate="always") as batch_op:
        batch_op.drop_column("content_hash")
        batch_op.drop_column("parsed_md_path")
        batch_op.drop_column("summary")
        batch_op.drop_column("keywords")
        batch_op.drop_column("scope")
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
