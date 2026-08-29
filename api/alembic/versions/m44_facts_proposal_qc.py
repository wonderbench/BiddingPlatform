"""m44: 事实表、章节 stale/成稿锁定。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m44_facts_proposal_qc"
down_revision: Union[str, None] = "m43_revision_snapshots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "project_facts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("fact_key", sa.String(length=64), nullable=False),
        sa.Column("fact_value", sa.String(length=2000), nullable=False),
        sa.Column("source_anchor", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="extracted"),
        sa.Column("scope", sa.String(length=16), nullable=False, server_default="project"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source_file_id", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("project_id", "fact_key", name="uq_project_facts_key"),
    )
    op.create_index("ix_project_facts_project_id", "project_facts", ["project_id"])
    op.add_column(
        "chapters",
        sa.Column("content_stale", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "chapters",
        sa.Column(
            "locked_from_proposal",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("chapters", "locked_from_proposal")
    op.drop_column("chapters", "content_stale")
    op.drop_index("ix_project_facts_project_id", table_name="project_facts")
    op.drop_table("project_facts")
