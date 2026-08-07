"""M18: outline_directions 章方向编辑弹窗字段。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m18_direction_edit_fields"
down_revision: Union[str, None] = "m17_outline_directions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "outline_directions",
        sa.Column("catalog_style", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "outline_directions",
        sa.Column("catalog_level", sa.Integer(), nullable=True),
    )
    op.add_column(
        "outline_directions",
        sa.Column("extra_require", sa.Text(), nullable=True),
    )
    op.add_column(
        "outline_directions",
        sa.Column("preview_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("outline_directions", "preview_json")
    op.drop_column("outline_directions", "extra_require")
    op.drop_column("outline_directions", "catalog_level")
    op.drop_column("outline_directions", "catalog_style")
