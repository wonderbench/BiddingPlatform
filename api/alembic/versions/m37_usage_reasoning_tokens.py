"""m37: UsageLog 扩展 reasoning_tokens（思考链 token 计量）。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m37_usage_reasoning_tokens"
down_revision: Union[str, None] = "m36_image_reference_integrity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("usage_logs") as batch:
        batch.add_column(
            sa.Column(
                "reasoning_tokens",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("usage_logs") as batch:
        batch.drop_column("reasoning_tokens")
