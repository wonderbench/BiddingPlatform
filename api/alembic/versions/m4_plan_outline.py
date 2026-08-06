"""M4: writing_plans / outline_nodes。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m4_plan_outline"
down_revision: Union[str, None] = "m3_parse_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "writing_plans",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("meta_json", sa.Text(), nullable=True),
        sa.Column("model_ref", sa.String(length=80), nullable=True),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id"),
    )

    op.create_table(
        "outline_nodes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("target_words", sa.Integer(), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column("score_refs_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["outline_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_outline_nodes_project_id", "outline_nodes", ["project_id"], unique=False)
    op.create_index("ix_outline_nodes_parent_id", "outline_nodes", ["parent_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_outline_nodes_parent_id", table_name="outline_nodes")
    op.drop_index("ix_outline_nodes_project_id", table_name="outline_nodes")
    op.drop_table("outline_nodes")
    op.drop_table("writing_plans")
