"""M7: knowledge_items 表。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m7_knowledge"
down_revision: Union[str, None] = "m6_exports"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("path", sa.String(length=1024), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_knowledge_items_user_id", "knowledge_items", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_knowledge_items_user_id", table_name="knowledge_items")
    op.drop_table("knowledge_items")
