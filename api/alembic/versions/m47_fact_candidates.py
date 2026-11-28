"""m47: 事实候选值表 project_fact_candidates（补遗/重解析冲突保留候选）。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m47_fact_candidates"
down_revision: Union[str, None] = "m46_proposal_pending"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "project_fact_candidates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "fact_id",
            sa.String(length=36),
            sa.ForeignKey("project_facts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("candidate_value", sa.String(length=2000), nullable=False),
        sa.Column("source_file_id", sa.String(length=36), nullable=True),
        sa.Column("source_kind", sa.String(length=16), nullable=False, server_default="original"),
        sa.Column("source_anchor", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_project_fact_candidates_fact_id", "project_fact_candidates", ["fact_id"])
    op.create_index(
        "ix_project_fact_candidates_project_id", "project_fact_candidates", ["project_id"]
    )
    # 存量 conflict 行来自旧逻辑：冲突时已把值覆盖为未确认的新值、原确认值丢失。
    # 新逻辑会把 conflict 行（保留原确认值）注入 Prompt，存量行若照此注入会带入未确认值，
    # 因此降级为 extracted（待确认），与旧版"不注入"的行为一致，由用户重新确认。
    op.execute(sa.text("UPDATE project_facts SET status = 'extracted' WHERE status = 'conflict'"))


def downgrade() -> None:
    op.drop_index("ix_project_fact_candidates_project_id", table_name="project_fact_candidates")
    op.drop_index("ix_project_fact_candidates_fact_id", table_name="project_fact_candidates")
    op.drop_table("project_fact_candidates")
