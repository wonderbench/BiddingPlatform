"""一次性运维命令：首个管理员引导。"""

from __future__ import annotations

import argparse
import sys
from uuid import uuid4

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_session_factory, init_db_engine
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.auth.security import hash_password


def count_active_admins(session) -> int:
    stmt = (
        select(func.count())
        .select_from(User)
        .where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
    )
    return int(session.scalar(stmt) or 0)


def bootstrap_admin(*, username: str, password: str, session=None) -> User:
    name = username.strip().lower()
    if not name or len(name) > 32:
        raise ValueError("用户名须为 1–32 字符")
    if len(password) < 8 or len(password) > 72:
        raise ValueError("密码须为 8–72 字符")

    owned = False
    if session is None:
        init_db_engine()
        session = get_session_factory()()
        owned = True
    try:
        admin_count = count_active_admins(session)
        if admin_count > 0:
            raise RuntimeError("已存在启用中的管理员，拒绝重复引导")
        existing = session.scalar(select(User).where(User.username == name))
        if existing is not None:
            raise RuntimeError(f"用户名「{name}」已存在")

        user = User(
            id=str(uuid4()),
            username=name,
            phone=None,
            password_hash=hash_password(password),
            nickname="系统管理员",
            role=UserRole.ADMIN.value,
            is_active=True,
            must_change_password=True,
            token_version=0,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        return user
    except Exception:
        session.rollback()
        raise
    finally:
        if owned:
            session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="标书 AI 运维命令")
    sub = parser.add_subparsers(dest="command", required=True)

    boot = sub.add_parser(
        "bootstrap-admin",
        help="在空库或无启用管理员时创建首个管理员（--password-stdin）",
    )
    boot.add_argument("--username", default="admin", help="管理员用户名，默认 admin")
    boot.add_argument(
        "--password-stdin",
        action="store_true",
        required=True,
        help="从标准输入读取密码（禁止命令行明文）",
    )

    args = parser.parse_args(argv)
    if args.command == "bootstrap-admin":
        password = sys.stdin.readline().rstrip("\n\r")
        if not password:
            print("未从 stdin 读到密码", file=sys.stderr)
            return 2
        try:
            user = bootstrap_admin(username=args.username, password=password)
        except Exception as exc:  # noqa: BLE001
            print(str(exc), file=sys.stderr)
            return 1
        env = get_settings().APP_ENV
        print(f"已创建管理员 {user.username} id={user.id} env={env}（首次登录须改密）")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
