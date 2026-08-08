"""M22: jobs.cancel_requested 协作取消标记。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m22_jobs_cancel_requested"
down_revision: Union[str, None] = "m21_outline_write_meta"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "cancel_requested",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )


def downgrade() -> None:
    op.drop_column("jobs", "cancel_requested")
