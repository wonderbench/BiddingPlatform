"""m39: chapter_key 回填 + (project_id, chapter_key) 部分唯一索引。"""

from __future__ import annotations

from typing import Sequence, Union
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "m39_chapter_key_unique_backfill"
down_revision: Union[str, None] = "m38_outline_write_lock_chapter_key"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # 方向：无 key 则分配
    dirs = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_directions ORDER BY project_id, sort"
        )
    ).fetchall()
    for row in dirs:
        if row.chapter_key:
            continue
        conn.execute(
            sa.text(
                "UPDATE outline_directions SET chapter_key = :ck WHERE id = :id"
            ),
            {"ck": str(uuid4()), "id": row.id},
        )

    # 刷新方向后再对齐 L1
    dirs = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_directions ORDER BY project_id, sort"
        )
    ).fetchall()
    by_project: dict[str, list] = {}
    for row in dirs:
        by_project.setdefault(row.project_id, []).append(row)

    l1_rows = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_nodes WHERE level = 1 ORDER BY project_id, sort"
        )
    ).fetchall()
    for node in l1_rows:
        if node.chapter_key:
            continue
        candidates = by_project.get(node.project_id) or []
        matched = next(
            (d for d in candidates if (d.title or "").strip() == (node.title or "").strip()),
            None,
        )
        if matched is None:
            # 同序兜底（仅迁移一次）
            same_sort = [d for d in candidates if int(d.sort) == int(node.sort)]
            matched = same_sort[0] if len(same_sort) == 1 else None
        if matched is not None and matched.chapter_key:
            ck = matched.chapter_key
        else:
            ck = str(uuid4())
            # 若恰好唯一标题匹配失败但只有一个同序方向无 key 冲突，写回方向
            if matched is not None and not matched.chapter_key:
                conn.execute(
                    sa.text(
                        "UPDATE outline_directions SET chapter_key = :ck WHERE id = :id"
                    ),
                    {"ck": ck, "id": matched.id},
                )
        conn.execute(
            sa.text("UPDATE outline_nodes SET chapter_key = :ck WHERE id = :id"),
            {"ck": ck, "id": node.id},
        )

    # SQLite 部分唯一索引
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
