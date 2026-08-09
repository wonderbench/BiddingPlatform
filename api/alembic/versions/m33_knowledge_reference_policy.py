"""m33: 知识引用三态策略——mode 字段 + 项目/节点引用表 + 历史回填。"""

from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m33_knowledge_reference_policy"
down_revision: Union[str, None] = "m32_usage_prompt_trace"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _loads_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [str(x).strip() for x in data if str(x).strip()]


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(
            sa.Column("knowledge_mode", sa.String(length=16), nullable=False, server_default="auto")
        )

    with op.batch_alter_table("outline_nodes") as batch:
        batch.add_column(
            sa.Column(
                "knowledge_mode",
                sa.String(length=16),
                nullable=False,
                server_default="inherit",
            )
        )

    op.create_table(
        "project_knowledge_refs",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_item_id", sa.String(length=36), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("selected_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["knowledge_item_id"], ["knowledge_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id", "knowledge_item_id"),
    )
    op.create_index(
        "ix_project_knowledge_refs_item",
        "project_knowledge_refs",
        ["knowledge_item_id"],
    )

    op.create_table(
        "outline_node_knowledge_refs",
        sa.Column("outline_node_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_item_id", sa.String(length=36), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("selected_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["outline_node_id"], ["outline_nodes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["knowledge_item_id"], ["knowledge_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("outline_node_id", "knowledge_item_id"),
    )
    op.create_index(
        "ix_outline_node_knowledge_refs_item",
        "outline_node_knowledge_refs",
        ["knowledge_item_id"],
    )

    conn = op.get_bind()

    # 项目：旧 knowledge_ids 非空 → selected；空 → auto
    projects = conn.execute(
        sa.text("SELECT id, knowledge_ids_json, user_id FROM projects")
    ).fetchall()
    for project_id, knowledge_ids_json, user_id in projects:
        ids = _loads_ids(knowledge_ids_json)
        mode = "selected" if ids else "auto"
        conn.execute(
            sa.text("UPDATE projects SET knowledge_mode = :mode WHERE id = :id"),
            {"mode": mode, "id": project_id},
        )
        for sort_order, kid in enumerate(ids):
            # 悬空 ID 跳过（FK）；迁移不阻断
            exists = conn.execute(
                sa.text("SELECT 1 FROM knowledge_items WHERE id = :id"),
                {"id": kid},
            ).fetchone()
            if not exists:
                continue
            conn.execute(
                sa.text(
                    "INSERT OR IGNORE INTO project_knowledge_refs "
                    "(project_id, knowledge_item_id, sort_order, selected_by) "
                    "VALUES (:pid, :kid, :sort, :by)"
                ),
                {"pid": project_id, "kid": kid, "sort": sort_order, "by": user_id},
            )

    # 节点：旧 write_meta.knowledge_ids 非空 → selected；空 → inherit
    nodes = conn.execute(
        sa.text("SELECT id, write_meta_json FROM outline_nodes")
    ).fetchall()
    for node_id, write_meta_json in nodes:
        ids: list[str] = []
        if write_meta_json:
            try:
                meta = json.loads(write_meta_json)
            except json.JSONDecodeError:
                meta = None
            if isinstance(meta, dict):
                raw = meta.get("knowledge_ids")
                if isinstance(raw, list):
                    ids = [str(x).strip() for x in raw if str(x).strip()]
        mode = "selected" if ids else "inherit"
        conn.execute(
            sa.text("UPDATE outline_nodes SET knowledge_mode = :mode WHERE id = :id"),
            {"mode": mode, "id": node_id},
        )
        for sort_order, kid in enumerate(ids):
            exists = conn.execute(
                sa.text("SELECT 1 FROM knowledge_items WHERE id = :id"),
                {"id": kid},
            ).fetchone()
            if not exists:
                continue
            conn.execute(
                sa.text(
                    "INSERT OR IGNORE INTO outline_node_knowledge_refs "
                    "(outline_node_id, knowledge_item_id, sort_order, selected_by) "
                    "VALUES (:nid, :kid, :sort, NULL)"
                ),
                {"nid": node_id, "kid": kid, "sort": sort_order},
            )


def downgrade() -> None:
    op.drop_index("ix_outline_node_knowledge_refs_item", table_name="outline_node_knowledge_refs")
    op.drop_table("outline_node_knowledge_refs")
    op.drop_index("ix_project_knowledge_refs_item", table_name="project_knowledge_refs")
    op.drop_table("project_knowledge_refs")
    with op.batch_alter_table("outline_nodes") as batch:
        batch.drop_column("knowledge_mode")
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("knowledge_mode")
