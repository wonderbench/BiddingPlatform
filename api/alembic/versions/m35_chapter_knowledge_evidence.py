"""m35: 章节知识注入证据表（K3）。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m35_chapter_knowledge_evidence"
down_revision: Union[str, None] = "m34_knowledge_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chapter_knowledge_evidence",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("chapter_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("chapter_version", sa.Integer(), nullable=False),
        sa.Column("knowledge_item_id", sa.String(length=36), nullable=True),
        sa.Column("knowledge_title_snapshot", sa.String(length=255), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), nullable=True),
        sa.Column("heading_path", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("retrieval_mode", sa.String(length=32), nullable=False),
        sa.Column("item_content_hash", sa.String(length=64), nullable=True),
        sa.Column("excerpt_text", sa.Text(), nullable=False),
        sa.Column("excerpt_hash", sa.String(length=64), nullable=False),
        sa.Column("prompt_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retriever_version", sa.String(length=32), nullable=False),
        sa.Column("knowledge_revision", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chapter_id"],
            ["chapters.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_item_id"],
            ["knowledge_items.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_chapter_knowledge_evidence_chapter_version",
        "chapter_knowledge_evidence",
        ["chapter_id", "chapter_version"],
        unique=False,
    )
    op.add_column(
        "chapters",
        sa.Column("knowledge_unused_reason", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chapters", "knowledge_unused_reason")
    op.drop_index(
        "ix_chapter_knowledge_evidence_chapter_version",
        table_name="chapter_knowledge_evidence",
    )
    op.drop_table("chapter_knowledge_evidence")
