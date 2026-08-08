"""M24: 系统图库 scope + 图片分类，支持预置扫描与检索。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m24_image_system_search"
down_revision: Union[str, None] = "m23_chapter_knowledge_hits"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("image_galleries", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column("scope", sa.String(length=16), nullable=False, server_default="user")
        )
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )

    op.execute(sa.text("UPDATE image_galleries SET scope = 'user' WHERE scope IS NULL OR scope = ''"))

    with op.batch_alter_table("gallery_images", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("category", sa.String(length=64), nullable=True))
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )


def downgrade() -> None:
    # 系统行 user_id 为空，须先删再恢复 NOT NULL
    op.execute(
        sa.text(
            "DELETE FROM gallery_images WHERE user_id IS NULL "
            "OR gallery_id IN (SELECT id FROM image_galleries WHERE scope = 'system' OR user_id IS NULL)"
        )
    )
    op.execute(
        sa.text("DELETE FROM image_galleries WHERE scope = 'system' OR user_id IS NULL")
    )

    with op.batch_alter_table("gallery_images", recreate="always") as batch_op:
        batch_op.drop_column("category")
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )

    with op.batch_alter_table("image_galleries", recreate="always") as batch_op:
        batch_op.drop_column("scope")
        batch_op.alter_column(
            "user_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
