"""M26: knowledge_items.category 分栏类目。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m26_knowledge_category"
down_revision: Union[str, None] = "m25_export_options"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "knowledge_items",
        sa.Column("category", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("knowledge_items", "category")
