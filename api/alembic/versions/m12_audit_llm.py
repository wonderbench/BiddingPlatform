"""M12: 标书审核 LLM 框架提取与质检字段。"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m12_audit_llm"
down_revision: Union[str, None] = "m11_enhancements"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("audit_projects", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("framework_confirmed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("framework_source", sa.String(16), nullable=True))
        batch_op.add_column(sa.Column("tender_text_path", sa.String(1024), nullable=True))
        batch_op.add_column(sa.Column("bid_text_path", sa.String(1024), nullable=True))
        batch_op.add_column(sa.Column("report_docx_path", sa.String(1024), nullable=True))
        batch_op.add_column(sa.Column("extract_job_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("check_job_id", sa.String(36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("audit_projects", recreate="always") as batch_op:
        batch_op.drop_column("check_job_id")
        batch_op.drop_column("extract_job_id")
        batch_op.drop_column("report_docx_path")
        batch_op.drop_column("bid_text_path")
        batch_op.drop_column("tender_text_path")
        batch_op.drop_column("framework_source")
        batch_op.drop_column("framework_confirmed_at")
