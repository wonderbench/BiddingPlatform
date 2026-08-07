"""种子账号标记首登必须改密（弱口令 123456 仍可用于本地演示，但须改密后进入业务）。"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "m19_seed_must_change_password"
down_revision: Union[str, None] = "m18_direction_edit_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SEED_USERNAMES = (
    "admin1",
    "admin2",
    "view",
    "toubiao1",
    "toubiao2",
    "toubiao3",
    "toubiao4",
    "toubiao5",
)

# 与 m8 种子一致：密码 123456
_SEED_PASSWORD_HASH = "$2b$12$tEoiViRF0BTMKd5kZRb/deUGo/.xAeaoFCYiuxZ..tgGJdYLCUpki"


def upgrade() -> None:
    conn = op.get_bind()
    for username in _SEED_USERNAMES:
        conn.execute(
            sa.text(
                """
                UPDATE users
                SET must_change_password = 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE username = :username
                  AND password_hash = :password_hash
                """
            ),
            {"username": username, "password_hash": _SEED_PASSWORD_HASH},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for username in _SEED_USERNAMES:
        conn.execute(
            sa.text(
                """
                UPDATE users
                SET must_change_password = 0,
                    updated_at = CURRENT_TIMESTAMP
                WHERE username = :username
                """
            ),
            {"username": username},
        )
