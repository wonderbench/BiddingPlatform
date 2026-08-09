"""m34: 知识分块表 + chunk 级 FTS5（证据表留给 K3 / m35）。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m34_knowledge_chunks"
down_revision: Union[str, None] = "m33_knowledge_reference_policy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_item_id", sa.String(length=36), nullable=False),
        sa.Column("heading_path", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("start_offset", sa.Integer(), nullable=True),
        sa.Column("end_offset", sa.Integer(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_item_id"],
            ["knowledge_items.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_knowledge_chunks_item_ordinal",
        "knowledge_chunks",
        ["knowledge_item_id", "chunk_index"],
        unique=False,
    )

    # FTS5 虚表：create_all / batch 不会创建；迁移与运行时 ensure_schema 双保险
    op.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_chunk_fts USING fts5(
            chunk_id UNINDEXED,
            item_id UNINDEXED,
            heading,
            body,
            tokenize='trigram'
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS knowledge_chunk_fts")
    op.drop_index("ix_knowledge_chunks_item_ordinal", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")
