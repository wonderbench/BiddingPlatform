"""m27: Job 幂等键 + 认领代数（fencing 辅助）。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m27_job_idempotency_fence"
down_revision: Union[str, None] = "m26_knowledge_category"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("idempotency_key", sa.String(length=64), nullable=True))
        batch.add_column(
            sa.Column("claim_generation", sa.Integer(), nullable=False, server_default="0")
        )
    # 同一用户下幂等键唯一（允许多个 NULL）
    op.create_index(
        "ux_jobs_user_idempotency",
        "jobs",
        ["user_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ux_jobs_user_idempotency", table_name="jobs")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("claim_generation")
        batch.drop_column("idempotency_key")
