"""M17: outline_directions — 章级编写方向。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m17_outline_directions"
down_revision: Union[str, None] = "m16_parse_boq_items"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "outline_directions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_outline_directions_project_id",
        "outline_directions",
        ["project_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_outline_directions_project_id", table_name="outline_directions")
    op.drop_table("outline_directions")
