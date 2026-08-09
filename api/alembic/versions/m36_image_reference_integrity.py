"""m36: 章节图片引用表 + 知识富化状态（I1 / G0）。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m36_image_reference_integrity"
down_revision: Union[str, None] = "m35_chapter_knowledge_evidence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chapter_image_refs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("chapter_id", sa.String(length=36), nullable=False),
        sa.Column("image_id", sa.String(length=36), nullable=False),
        sa.Column("alt", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["chapter_id"], ["chapters.id"], ondelete="CASCADE"),
        # 有引用时禁止静默删图；业务层先返回 409 IMAGE_IN_USE
        sa.ForeignKeyConstraint(["image_id"], ["gallery_images.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chapter_id", "image_id", name="uq_chapter_image_refs_chapter_image"),
    )
    op.create_index(
        "ix_chapter_image_refs_image_id",
        "chapter_image_refs",
        ["image_id"],
        unique=False,
    )

    # 从现有正文 Markdown 回填引用（仅识别图库鉴权 URL）
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, content_md FROM chapters")).fetchall()
    import re
    from uuid import uuid4

    md_re = re.compile(
        r"!\[([^\]]*)\]\(([^)]*?/api/v1/images/images/([^/]+)/file[^)]*)\)"
    )
    image_ids = {
        r[0]
        for r in conn.execute(sa.text("SELECT id FROM gallery_images")).fetchall()
    }
    for chapter_id, content_md in rows:
        text = content_md or ""
        seen: set[str] = set()
        for match in md_re.finditer(text):
            image_id = match.group(3)
            if image_id in seen or image_id not in image_ids:
                continue
            seen.add(image_id)
            alt = (match.group(1) or "").strip()[:512] or None
            conn.execute(
                sa.text(
                    "INSERT INTO chapter_image_refs (id, chapter_id, image_id, alt) "
                    "VALUES (:id, :chapter_id, :image_id, :alt)"
                ),
                {
                    "id": str(uuid4()),
                    "chapter_id": chapter_id,
                    "image_id": image_id,
                    "alt": alt,
                },
            )

    op.add_column(
        "knowledge_items",
        sa.Column(
            "enrich_status",
            sa.String(length=16),
            nullable=False,
            server_default="pending",
        ),
    )
    # 已有摘要/关键词视为富化完成；非 ready 解析态保持 pending
    conn.execute(
        sa.text(
            """
            UPDATE knowledge_items
            SET enrich_status = CASE
                WHEN status != 'ready' THEN 'pending'
                WHEN (keywords IS NOT NULL AND keywords != '')
                  OR (summary IS NOT NULL AND summary != '') THEN 'ready'
                WHEN scope = 'system' THEN 'ready'
                ELSE 'pending'
            END
            """
        )
    )


def downgrade() -> None:
    op.drop_column("knowledge_items", "enrich_status")
    op.drop_index("ix_chapter_image_refs_image_id", table_name="chapter_image_refs")
    op.drop_table("chapter_image_refs")
