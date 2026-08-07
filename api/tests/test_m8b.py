"""M8b：系统 Key 门禁、管理端 API、改密。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _headers(client: TestClient, db: Session, username: str, role: str, password: str = "123456") -> dict:
    create_user(db, username, role, password=password)
    token = login_token(client, username, password)
    return {"Authorization": f"Bearer {token}"}


def test_worker_cannot_create_provider(client: TestClient, db_session: Session) -> None:
    headers = _headers(client, db_session, "w_key", UserRole.WORKER.value)
    resp = client.post(
        "/api/v1/settings/providers",
        headers=headers,
        json={
            "name": "X",
            "protocol": "openai",
            "base_url": "https://api.example.com",
            "api_key": "sk-test",
        },
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == 40312


def test_admin_can_create_provider(client: TestClient, db_session: Session) -> None:
    headers = _headers(client, db_session, "a_key", UserRole.ADMIN.value)
    resp = client.post(
        "/api/v1/settings/providers",
        headers=headers,
        json={
            "name": "AdminProv",
            "protocol": "openai",
            "base_url": "https://api.example.com",
            "api_key": "sk-admin-key",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["api_key_hint"] == "****-key"


def test_worker_denied_admin_usage(client: TestClient, db_session: Session) -> None:
    headers = _headers(client, db_session, "w_admin", UserRole.WORKER.value)
    resp = client.get("/api/v1/admin/usage", headers=headers)
    assert resp.status_code == 403
    assert resp.json()["code"] == 40310


def test_admin_can_query_usage_and_activities(client: TestClient, db_session: Session) -> None:
    headers = _headers(client, db_session, "a_usage", UserRole.ADMIN.value)
    usage = client.get("/api/v1/admin/usage", headers=headers)
    assert usage.status_code == 200
    activities = client.get("/api/v1/admin/activities", headers=headers)
    assert activities.status_code == 200
    assert "items" in activities.json()["data"]


def test_password_change_happy_path(client: TestClient, db_session: Session) -> None:
    password = "123456"
    new_password = "654321"
    create_user(db_session, "pwd_user", UserRole.WORKER.value, password=password)
    token = login_token(client, "pwd_user", password)
    headers = {"Authorization": f"Bearer {token}"}
    changed = client.post(
        "/api/v1/auth/me/password",
        headers=headers,
        json={"old_password": password, "new_password": new_password},
    )
    assert changed.status_code == 200
    old_login = client.post(
        "/api/v1/auth/login",
        json={"username": "pwd_user", "password": password},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/v1/auth/login",
        json={"username": "pwd_user", "password": new_password},
    )
    assert new_login.status_code == 200
