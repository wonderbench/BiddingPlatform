"""m42: 流程图编辑器与图库图片内容版本。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m42_diagram_editor"
down_revision: Union[str, None] = "m41_integration_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("gallery_images") as batch:
        batch.add_column(sa.Column("content_version", sa.Integer(), server_default="1", nullable=False))
        batch.add_column(sa.Column("sha256", sa.String(length=64), nullable=True))
        batch.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("CURRENT_TIMESTAMP"),
                nullable=False,
            )
        )

    op.create_table(
        "diagram_projects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("source_path", sa.String(length=1024), nullable=True),
        sa.Column("source_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=True),
        sa.Column("publish_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("published_source_version", sa.Integer(), nullable=True),
        sa.Column("published_source_sha256", sa.String(length=64), nullable=True),
        sa.Column("published_image_id", sa.String(length=36), nullable=True),
        sa.Column("published_gallery_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["published_gallery_id"], ["image_galleries.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["published_image_id"], ["gallery_images.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_diagram_projects_user_id", "diagram_projects", ["user_id"])
    op.create_index("ix_diagram_projects_published_image_id", "diagram_projects", ["published_image_id"])
    op.create_index("ix_diagram_projects_published_gallery_id", "diagram_projects", ["published_gallery_id"])

    op.create_table(
        "diagram_idempotency_keys",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["diagram_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "project_id", "key", name="uq_diagram_idempotency"),
    )
    op.create_index("ix_diagram_idempotency_keys_user_id", "diagram_idempotency_keys", ["user_id"])
    op.create_index("ix_diagram_idempotency_keys_project_id", "diagram_idempotency_keys", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_diagram_idempotency_keys_project_id", table_name="diagram_idempotency_keys")
    op.drop_index("ix_diagram_idempotency_keys_user_id", table_name="diagram_idempotency_keys")
    op.drop_table("diagram_idempotency_keys")
    op.drop_index("ix_diagram_projects_published_gallery_id", table_name="diagram_projects")
    op.drop_index("ix_diagram_projects_published_image_id", table_name="diagram_projects")
    op.drop_index("ix_diagram_projects_user_id", table_name="diagram_projects")
    op.drop_table("diagram_projects")
    with op.batch_alter_table("gallery_images") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("sha256")
        batch.drop_column("content_version")
