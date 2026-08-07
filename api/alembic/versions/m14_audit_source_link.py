"""M14: audit_projects.source_project_id + audit_findings.chapter_title。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m14_audit_source_link"
down_revision: Union[str, None] = "m13b_knowledge_refs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("audit_projects", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("source_project_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_audit_projects_source_project_id",
            "projects",
            ["source_project_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_audit_projects_source_project_id",
            ["source_project_id"],
            unique=False,
        )

    with op.batch_alter_table("audit_findings", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("chapter_title", sa.String(length=512), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("audit_findings", recreate="always") as batch_op:
        batch_op.drop_column("chapter_title")

    with op.batch_alter_table("audit_projects", recreate="always") as batch_op:
        batch_op.drop_index("ix_audit_projects_source_project_id")
        batch_op.drop_constraint("fk_audit_projects_source_project_id", type_="foreignkey")
        batch_op.drop_column("source_project_id")
