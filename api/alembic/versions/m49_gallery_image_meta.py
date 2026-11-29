"""m49: 图库图片元数据（说明 + 标签）。

注意：依赖 m48_llm_cost_prices。
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m49_gallery_image_meta"
down_revision: Union[str, None] = "m48_llm_cost_prices"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("gallery_images") as batch:
        batch.add_column(sa.Column("description", sa.Text(), nullable=True))
    op.create_table(
        "gallery_image_tags",
        sa.Column(
            "image_id",
            sa.String(length=36),
            sa.ForeignKey("gallery_images.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tag", sa.String(length=32), primary_key=True),
    )
    op.create_index("ix_gallery_image_tags_tag", "gallery_image_tags", ["tag"])


def downgrade() -> None:
    op.drop_index("ix_gallery_image_tags_tag", table_name="gallery_image_tags")
    op.drop_table("gallery_image_tags")
    with op.batch_alter_table("gallery_images") as batch:
        batch.drop_column("description")
