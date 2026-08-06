"""鉴权与项目归属最小回归。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.main import app
from app.models import Base


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_register_login_and_project_ownership(client: TestClient) -> None:
    phone_a = "13800138001"
    phone_b = "13800138002"
    password = "Passw0rd1"

    reg = client.post(
        "/api/v1/auth/register",
        json={"phone": phone_a, "password": password, "nickname": "Alice"},
    )
    assert reg.status_code == 200
    assert reg.json()["code"] == 0
    assert reg.json()["data"]["phone"] == phone_a

    login_a = client.post(
        "/api/v1/auth/login",
        json={"phone": phone_a, "password": password},
    )
    assert login_a.status_code == 200
    token_a = login_a.json()["data"]["access_token"]
    assert token_a

    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert me.status_code == 200
    assert me.json()["data"]["nickname"] == "Alice"

    created = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"title": "道路养护标书", "biz_type": "工程"},
    )
    assert created.status_code == 200
    project_id = created.json()["data"]["id"]

    listed = client.get(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert listed.status_code == 200
    assert len(listed.json()["data"]) == 1
    assert listed.json()["data"][0]["id"] == project_id

    # 另一用户不可见、不可读该项目
    client.post(
        "/api/v1/auth/register",
        json={"phone": phone_b, "password": password},
    )
    login_b = client.post(
        "/api/v1/auth/login",
        json={"phone": phone_b, "password": password},
    )
    token_b = login_b.json()["data"]["access_token"]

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
