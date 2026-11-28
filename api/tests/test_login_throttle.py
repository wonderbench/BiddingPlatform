"""登录限流落库：计数跨会话/重启保留、窗口过期、成功重置、过期行清理。"""

from collections.abc import Generator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.domains.auth import login_throttle as lt
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import TooManyLoginAttemptsError
from app.domains.auth.models import LoginAttempt
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user


@pytest.fixture()
def factory(tmp_path) -> Generator[sessionmaker[Session], None, None]:
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(bind=engine)
    yield sessionmaker(bind=engine, autoflush=False, autocommit=False)
    engine.dispose()


def _fail(db: Session, n: int, user: str = "alice", ip: str = "1.1.1.1") -> None:
    for _ in range(n):
        lt.record_login_failure(db, user, ip)


def test_lock_survives_new_session(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        _fail(db, lt.LOGIN_FAIL_MAX - 1)
        lt.check_login_rate_limit(db, "alice", "1.1.1.1")  # 未到阈值
        _fail(db, 1)
    # 模拟进程重启：全新 Session，无任何进程内状态
    with factory() as db:
        with pytest.raises(TooManyLoginAttemptsError):
            lt.check_login_rate_limit(db, "alice", "1.1.1.1")
        lt.check_login_rate_limit(db, "alice", "2.2.2.2")  # 不同 IP 不受影响
        lt.check_login_rate_limit(db, "bob", "1.1.1.1")


def test_window_expiry_unlocks_and_resets(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        _fail(db, lt.LOGIN_FAIL_MAX)
        later = lt._now() + timedelta(seconds=lt.LOGIN_FAIL_WINDOW_SEC + 1)
        lt.check_login_rate_limit(db, "alice", "1.1.1.1", now=later)
        assert lt.record_login_failure(db, "alice", "1.1.1.1", now=later) == 1


def test_clear_and_stale_cleanup(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        _fail(db, 3, user="old")
        _fail(db, 2, user="alice")
        lt.clear_login_failures(db, "alice", "1.1.1.1")
        db.commit()
        assert (
            db.scalar(select(func.count()).select_from(LoginAttempt).where(LoginAttempt.username == "alice"))
            == 0
        )
        later = lt._now() + timedelta(seconds=lt.LOGIN_FAIL_WINDOW_SEC + 5)
        lt.record_login_failure(db, "new", "9.9.9.9", now=later)
        assert set(db.scalars(select(LoginAttempt.username))) == {"new"}  # 过期行已被清理


def test_login_api_429_persisted_and_reset_on_success(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        create_user(db, "carol", UserRole.WORKER, "right-pass-1")

    def _override() -> Generator[Session, None, None]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_db] = _override
    try:
        with TestClient(app) as c:
            for _ in range(lt.LOGIN_FAIL_MAX):
                r = c.post("/api/v1/auth/login", json={"username": "carol", "password": "wrong-pass"})
                assert r.status_code == 401
            r = c.post("/api/v1/auth/login", json={"username": "carol", "password": "right-pass-1"})
            assert r.status_code == 429 and r.json()["code"] == 42901
        with factory() as db:
            db.query(LoginAttempt).delete()
            db.commit()
        with TestClient(app) as c:
            for _ in range(3):
                c.post("/api/v1/auth/login", json={"username": "carol", "password": "wrong-pass"})
            ok = c.post("/api/v1/auth/login", json={"username": "carol", "password": "right-pass-1"})
            assert ok.status_code == 200
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(LoginAttempt)) == 0
    finally:
        app.dependency_overrides.clear()
