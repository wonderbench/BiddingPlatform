"""M15: parse_results.boq_text — 工程量清单启发式文本。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m15_parse_boq"
down_revision: Union[str, None] = "m14_audit_source_link"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("parse_results") as batch_op:
        batch_op.add_column(sa.Column("boq_text", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("parse_results") as batch_op:
        batch_op.drop_column("boq_text")
