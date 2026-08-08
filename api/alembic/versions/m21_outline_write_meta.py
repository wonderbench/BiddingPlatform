"""M21: outline_nodes 节点写作设置（Step4 write_meta）。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m21_outline_write_meta"
down_revision: Union[str, None] = "m20_outline_word_length_basis"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "outline_nodes",
        sa.Column("write_meta_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("outline_nodes", "write_meta_json")
