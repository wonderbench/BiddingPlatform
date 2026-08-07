"""M13b: projects.knowledge_ids_json 显式知识库引用。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m13b_knowledge_refs"
down_revision: Union[str, None] = "m13_knowledge_fts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("projects", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("knowledge_ids_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects", recreate="always") as batch_op:
        batch_op.drop_column("knowledge_ids_json")
