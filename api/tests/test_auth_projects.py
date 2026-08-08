"""鉴权与项目归属最小回归。"""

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


def test_register_closed(client: TestClient) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "anyone", "password": "123456"},
    )
    assert reg.status_code == 410
    assert reg.json()["code"] == 41001


def test_login_username_and_project_roles(client: TestClient, db_session: Session) -> None:
    worker_a = create_user(db_session, "worker_a", UserRole.WORKER.value, nickname="A")
    worker_b = create_user(db_session, "worker_b", UserRole.WORKER.value)
    admin = create_user(db_session, "admin_test", UserRole.ADMIN.value)
    viewer = create_user(db_session, "viewer_test", UserRole.VIEWER.value)

    token_a = login_token(client, worker_a.username)
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_a}"})
    assert me.status_code == 200
    assert me.json()["data"]["username"] == worker_a.username
    assert me.json()["data"]["nickname"] == "A"
    assert "phone" not in me.json()["data"]

    created = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token_a}"},
        json={
            "title": "道路养护标书",
            "biz_type": "道路工程",
            "knowledge_ids": ["kb-a", "kb-b"],
        },
    )
    assert created.status_code == 200
    project_id = created.json()["data"]["id"]
    assert created.json()["data"]["knowledge_ids"] == ["kb-a", "kb-b"]

    got = client.get(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert got.status_code == 200
    assert got.json()["data"]["knowledge_ids"] == ["kb-a", "kb-b"]

    patched = client.patch(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"knowledge_ids": ["kb-c"]},
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["knowledge_ids"] == ["kb-c"]

    token_b = login_token(client, worker_b.username)
    listed_b = client.get(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert listed_b.status_code == 200
    assert listed_b.json()["data"] == []

    foreign = client.get(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert foreign.status_code == 404
    assert foreign.json()["code"] == 40401

    token_admin = login_token(client, admin.username)
    admin_get = client.get(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token_admin}"},
    )
    assert admin_get.status_code == 200

    admin_list = client.get(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token_admin}"},
    )
    assert any(p["id"] == project_id for p in admin_list.json()["data"])

    delete_worker = client.delete(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert delete_worker.status_code == 403
    assert delete_worker.json()["code"] == 40311

    delete_admin = client.delete(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token_admin}"},
    )
    assert delete_admin.status_code == 200

    token_viewer = login_token(client, viewer.username)
    viewer_create = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token_viewer}"},
        json={"title": "观察员项目", "biz_type": "道路工程"},
    )
    assert viewer_create.status_code == 403
    assert viewer_create.json()["code"] == 40313
