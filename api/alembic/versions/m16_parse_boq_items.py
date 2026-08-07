"""M16: parse_results.boq_items_json — 结构化清单行。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m16_parse_boq_items"
down_revision: Union[str, None] = "m15_parse_boq"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("parse_results") as batch_op:
        batch_op.add_column(sa.Column("boq_items_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("parse_results") as batch_op:
        batch_op.drop_column("boq_items_json")
