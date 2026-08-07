"""M20: outline_nodes 智能分配依据文案。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m20_outline_word_length_basis"
down_revision: Union[str, None] = "m19_seed_must_change_password"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "outline_nodes",
        sa.Column("word_length_basis", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("outline_nodes", "word_length_basis")
