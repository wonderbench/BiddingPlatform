"""首个管理员引导命令。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.cli import bootstrap_admin, main
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.models import Base
from tests.auth_helpers import create_user


@pytest.fixture()
def session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def test_bootstrap_admin_on_empty_db(session: Session) -> None:
    user = bootstrap_admin(username="Admin", password="s3cret!!", session=session)
    assert user.username == "admin"
    assert user.role == UserRole.ADMIN.value
    assert user.must_change_password is True
    assert user.is_active is True


def test_bootstrap_admin_rejects_when_admin_exists(session: Session) -> None:
    create_user(session, "boss", UserRole.ADMIN.value, password="password1")
    session.commit()
    with pytest.raises(RuntimeError, match="已存在启用中的管理员"):
        bootstrap_admin(username="admin", password="s3cret!!", session=session)


def test_bootstrap_admin_allows_when_only_inactive_admin(session: Session) -> None:
    existing = create_user(session, "old", UserRole.ADMIN.value, password="password1")
    existing.is_active = False
    session.commit()
    user = bootstrap_admin(username="admin", password="s3cret!!", session=session)
    assert user.username == "admin"


def test_cli_requires_password_stdin() -> None:
    with pytest.raises(SystemExit):
        main(["bootstrap-admin"])
