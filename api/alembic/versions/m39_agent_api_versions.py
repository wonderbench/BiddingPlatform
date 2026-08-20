"""m39: 解析与目录树的外部协同乐观版本。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m39_agent_api_versions"
down_revision: Union[str, None] = "m40_chapter_key_dedupe_safe"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("parse_results") as batch:
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("outline_revision", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("outline_revision")
    with op.batch_alter_table("parse_results") as batch:
        batch.drop_column("revision")
