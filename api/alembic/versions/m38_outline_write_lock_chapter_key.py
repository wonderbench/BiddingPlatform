"""m38: 项目目录写锁 + 方向/节点 chapter_key。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m38_outline_write_lock_chapter_key"
down_revision: Union[str, None] = "m37_usage_reasoning_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "project_outline_write_locks",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column(
            "acquired_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id"),
    )
    op.create_index(
        "ix_project_outline_write_locks_job_id",
        "project_outline_write_locks",
        ["job_id"],
    )

    with op.batch_alter_table("outline_directions") as batch:
        batch.add_column(sa.Column("chapter_key", sa.String(length=36), nullable=True))
    op.create_index(
        "ix_outline_directions_chapter_key",
        "outline_directions",
        ["chapter_key"],
    )

    with op.batch_alter_table("outline_nodes") as batch:
        batch.add_column(sa.Column("chapter_key", sa.String(length=36), nullable=True))
    op.create_index(
        "ix_outline_nodes_chapter_key",
        "outline_nodes",
        ["chapter_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_outline_nodes_chapter_key", table_name="outline_nodes")
    with op.batch_alter_table("outline_nodes") as batch:
        batch.drop_column("chapter_key")
    op.drop_index("ix_outline_directions_chapter_key", table_name="outline_directions")
    with op.batch_alter_table("outline_directions") as batch:
        batch.drop_column("chapter_key")
    op.drop_index(
        "ix_project_outline_write_locks_job_id",
        table_name="project_outline_write_locks",
    )
    op.drop_table("project_outline_write_locks")
