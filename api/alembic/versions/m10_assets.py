"""M10: 图片库与企业信息表。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m10_assets"
down_revision: Union[str, None] = "m9_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "image_galleries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_image_galleries_user_id", "image_galleries", ["user_id"], unique=False)

    op.create_table(
        "gallery_images",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("gallery_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("path", sa.String(length=1024), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["gallery_id"], ["image_galleries.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gallery_images_gallery_id", "gallery_images", ["gallery_id"], unique=False)
    op.create_index("ix_gallery_images_user_id", "gallery_images", ["user_id"], unique=False)

    op.create_table(
        "enterprise_profiles",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("basic_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("certificates_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("personnel_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("performance_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("finance_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("enterprise_profiles")
    op.drop_index("ix_gallery_images_user_id", table_name="gallery_images")
    op.drop_index("ix_gallery_images_gallery_id", table_name="gallery_images")
    op.drop_table("gallery_images")
    op.drop_index("ix_image_galleries_user_id", table_name="image_galleries")
    op.drop_table("image_galleries")
