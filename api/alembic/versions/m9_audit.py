"""M9: audit_projects / audit_findings 表。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m9_audit"
down_revision: Union[str, None] = "m8_auth_roles_logs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_projects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("tender_path", sa.String(length=1024), nullable=True),
        sa.Column("tender_name", sa.String(length=512), nullable=True),
        sa.Column("bid_path", sa.String(length=1024), nullable=True),
        sa.Column("bid_name", sa.String(length=512), nullable=True),
        sa.Column("check_types_json", sa.Text(), nullable=True),
        sa.Column("risk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("framework_json", sa.Text(), nullable=True),
        sa.Column("report_summary_json", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_projects_user_id", "audit_projects", ["user_id"], unique=False)

    op.create_table(
        "audit_findings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["audit_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_findings_project_id", "audit_findings", ["project_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_findings_project_id", table_name="audit_findings")
    op.drop_table("audit_findings")
    op.drop_index("ix_audit_projects_user_id", table_name="audit_projects")
    op.drop_table("audit_projects")
