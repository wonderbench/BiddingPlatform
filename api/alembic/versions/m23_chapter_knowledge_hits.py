"""M23: chapters.knowledge_hits_json 撰写命中知识库 ID/标题。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m23_chapter_knowledge_hits"
down_revision: Union[str, None] = "m22_jobs_cancel_requested"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chapters",
        sa.Column("knowledge_hits_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chapters", "knowledge_hits_json")
