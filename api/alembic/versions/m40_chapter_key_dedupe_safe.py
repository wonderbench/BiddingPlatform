"""m40: 脏 chapter_key 去重/对齐后再确保部分唯一索引。"""

from __future__ import annotations

from typing import Sequence, Union
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "m40_chapter_key_dedupe_safe"
down_revision: Union[str, None] = "m39_chapter_key_unique_backfill"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # 先去掉可能失败的旧唯一索引，便于去重
    op.execute(sa.text("DROP INDEX IF EXISTS uq_outline_directions_project_chapter_key"))
    op.execute(sa.text("DROP INDEX IF EXISTS uq_outline_nodes_l1_project_chapter_key"))

    dirs = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_directions ORDER BY project_id, sort, id"
        )
    ).fetchall()
    seen_dir: dict[tuple[str, str], str] = {}
    for row in dirs:
        ck = (row.chapter_key or "").strip()
        if not ck:
            ck = str(uuid4())
            conn.execute(
                sa.text("UPDATE outline_directions SET chapter_key = :ck WHERE id = :id"),
                {"ck": ck, "id": row.id},
            )
        key = (row.project_id, ck)
        if key in seen_dir:
            ck = str(uuid4())
            conn.execute(
                sa.text("UPDATE outline_directions SET chapter_key = :ck WHERE id = :id"),
                {"ck": ck, "id": row.id},
            )
            key = (row.project_id, ck)
        seen_dir[key] = row.id

    # 刷新方向表
    dirs = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_directions ORDER BY project_id, sort, id"
        )
    ).fetchall()
    by_project: dict[str, list] = {}
    for row in dirs:
        by_project.setdefault(row.project_id, []).append(row)

    l1_rows = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_nodes WHERE level = 1 ORDER BY project_id, sort, id"
        )
    ).fetchall()
    seen_l1: dict[tuple[str, str], str] = {}
    for node in l1_rows:
        candidates = by_project.get(node.project_id) or []
        ck = (node.chapter_key or "").strip()
        matched = None
        if ck:
            matched = next((d for d in candidates if (d.chapter_key or "").strip() == ck), None)
        if matched is None:
            matched = next(
                (d for d in candidates if (d.title or "").strip() == (node.title or "").strip()),
                None,
            )
        if matched is None:
            same_sort = [d for d in candidates if int(d.sort) == int(node.sort)]
            matched = same_sort[0] if len(same_sort) == 1 else None
        if matched is not None and (matched.chapter_key or "").strip():
            ck = matched.chapter_key.strip()
        elif not ck:
            ck = str(uuid4())
        # L1 项目内唯一
        key = (node.project_id, ck)
        if key in seen_l1:
            ck = str(uuid4())
            key = (node.project_id, ck)
        seen_l1[key] = node.id
        conn.execute(
            sa.text("UPDATE outline_nodes SET chapter_key = :ck WHERE id = :id"),
            {"ck": ck, "id": node.id},
        )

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
