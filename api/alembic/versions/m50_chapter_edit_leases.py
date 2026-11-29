"""m50: chapter_edit_leases 章节软编辑租约。

注意：依赖 m49_gallery_image_meta。
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m50_chapter_edit_leases"
down_revision: Union[str, None] = "m49_gallery_image_meta"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chapter_edit_leases",
        sa.Column("chapter_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("username", sa.String(length=32), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["chapter_id"], ["chapters.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("chapter_id"),
    )
    op.create_index(
        "ix_chapter_edit_leases_project_id", "chapter_edit_leases", ["project_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_chapter_edit_leases_project_id", table_name="chapter_edit_leases")
    op.drop_table("chapter_edit_leases")
