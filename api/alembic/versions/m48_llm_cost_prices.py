"""m48: LLM 模型单价与项目软预算（成本基线）。

注意：依赖 m47_fact_candidates。
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m48_llm_cost_prices"
down_revision: Union[str, None] = "m47_fact_candidates"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "llm_model_prices",
        sa.Column("model", sa.String(length=128), primary_key=True),
        sa.Column("input_per_1m_cny", sa.Float(), nullable=False),
        sa.Column("output_per_1m_cny", sa.Float(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_table(
        "project_cost_budgets",
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("budget_cny", sa.Float(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("project_cost_budgets")
    op.drop_table("llm_model_prices")
