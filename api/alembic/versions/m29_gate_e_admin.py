"""m29: Gate E——token_version / usage 指标 / finding 复核备注。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m29_gate_e_admin"
down_revision: Union[str, None] = "m28_gate_b_rollback"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("usage_logs") as batch:
        batch.add_column(sa.Column("duration_ms", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("ttft_ms", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("est_cost_cny", sa.Float(), nullable=True))
        batch.add_column(sa.Column("prompt_key", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("prompt_version", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("retries", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("fallback", sa.String(length=32), nullable=True))

    with op.batch_alter_table("audit_findings") as batch:
        batch.add_column(sa.Column("review_note", sa.Text(), nullable=True))
        batch.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("reviewed_by", sa.String(length=36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("audit_findings") as batch:
        batch.drop_column("reviewed_by")
        batch.drop_column("reviewed_at")
        batch.drop_column("review_note")

    with op.batch_alter_table("usage_logs") as batch:
        batch.drop_column("fallback")
        batch.drop_column("retries")
        batch.drop_column("prompt_version")
        batch.drop_column("prompt_key")
        batch.drop_column("est_cost_cny")
        batch.drop_column("ttft_ms")
        batch.drop_column("duration_ms")

    with op.batch_alter_table("users") as batch:
        batch.drop_column("last_login_at")
        batch.drop_column("token_version")
