"""M5: chapters。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m5_chapters"
down_revision: Union[str, None] = "m4_plan_outline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chapters",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("outline_node_id", sa.String(length=36), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("model_used", sa.String(length=80), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["outline_node_id"], ["outline_nodes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("outline_node_id"),
    )
    op.create_index("ix_chapters_project_id", "chapters", ["project_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chapters_project_id", table_name="chapters")
    op.drop_table("chapters")
