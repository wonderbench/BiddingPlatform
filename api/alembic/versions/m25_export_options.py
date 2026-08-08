"""M25: 导出 options_json + 项目 export_prefs_json。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m25_export_options"
down_revision: Union[str, None] = "m24_image_system_search"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("exports", sa.Column("options_json", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("export_prefs_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "export_prefs_json")
    op.drop_column("exports", "options_json")
