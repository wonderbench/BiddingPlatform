"""m31: 工程类别子型/详情字段 + 历史 biz_type 归一。

- 新增 projects.biz_subtype / biz_detail
- 监理 → 监理检测 + 子型监理
- 服务/货物/信息化/IT信息 → 其他（详情待用户补）
- 「工程」保留原值，读取侧标记待确认，不自动迁为道路工程
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m31_project_industry_fields"
down_revision: Union[str, None] = "m30_prod_clear_demo_seeds"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("biz_subtype", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("biz_detail", sa.String(length=80), nullable=True))

    conn = op.get_bind()
    # 历史「监理」升为监理检测并固定子型
    conn.execute(
        sa.text(
            "UPDATE projects SET biz_type = :nt, biz_subtype = :st "
            "WHERE biz_type = :ot"
        ),
        {"nt": "监理检测", "st": "监理", "ot": "监理"},
    )
    # 旧招采泛类 → 其他；具体类别由用户在解析确认前补录
    for legacy in ("服务", "货物", "信息化", "IT信息"):
        conn.execute(
            sa.text("UPDATE projects SET biz_type = :nt WHERE biz_type = :ot"),
            {"nt": "其他", "ot": legacy},
        )
    # 「工程」故意不迁移：保留待用户确认（见 industry_needs_confirmation）


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("biz_detail")
        batch.drop_column("biz_subtype")
