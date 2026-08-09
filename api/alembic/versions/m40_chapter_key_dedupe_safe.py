"""m40: 幂等再跑联合清洗并确保部分唯一索引。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.domains.outline.chapter_key_migrate import joint_clean_chapter_keys

revision: str = "m40_chapter_key_dedupe_safe"
down_revision: Union[str, None] = "m39_chapter_key_unique_backfill"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(sa.text("DROP INDEX IF EXISTS uq_outline_directions_project_chapter_key"))
    op.execute(sa.text("DROP INDEX IF EXISTS uq_outline_nodes_l1_project_chapter_key"))
    joint_clean_chapter_keys(conn)
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_outline_directions_project_chapter_key "
            "ON outline_directions (project_id, chapter_key) "
            "WHERE chapter_key IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_outline_nodes_l1_project_chapter_key "
            "ON outline_nodes (project_id, chapter_key) "
            "WHERE level = 1 AND chapter_key IS NOT NULL"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS uq_outline_nodes_l1_project_chapter_key"))
    op.execute(sa.text("DROP INDEX IF EXISTS uq_outline_directions_project_chapter_key"))
