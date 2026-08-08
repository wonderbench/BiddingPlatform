"""m32: UsageLog 扩展——rendered hash / 行业 Profile / 字符与截断门禁字段。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m32_usage_prompt_trace"
down_revision: Union[str, None] = "m31_project_industry_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("usage_logs") as batch:
        batch.add_column(sa.Column("rendered_prompt_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("industry_profile", sa.String(length=48), nullable=True))
        batch.add_column(sa.Column("input_chars", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("output_chars", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("requested_max_tokens", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("finish_reason", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("validation_status", sa.String(length=24), nullable=True))
        batch.add_column(sa.Column("context_truncated", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("usage_logs") as batch:
        batch.drop_column("context_truncated")
        batch.drop_column("validation_status")
        batch.drop_column("finish_reason")
        batch.drop_column("requested_max_tokens")
        batch.drop_column("output_chars")
        batch.drop_column("input_chars")
        batch.drop_column("industry_profile")
        batch.drop_column("rendered_prompt_hash")
