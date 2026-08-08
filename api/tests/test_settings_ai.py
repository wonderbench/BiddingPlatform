"""AI 设置 API：密钥脱敏与归属。"""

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


def _admin_token(client: TestClient, db_session: Session, username: str = "settings_admin") -> str:
    password = "Passw0rd1"
    create_user(db_session, username, UserRole.ADMIN.value, password=password)
    return login_token(client, username, password)


def _worker_token(client: TestClient, db_session: Session, username: str = "settings_worker") -> str:
    password = "Passw0rd1"
    create_user(db_session, username, UserRole.WORKER.value, password=password)
    return login_token(client, username, password)


def test_provider_create_lists_masked_key(client: TestClient, db_session: Session) -> None:
    token = _admin_token(client, db_session)
    fake_key = "sk-fake-secret-key-ab12"
    created = client.post(
        "/api/v1/settings/providers",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Test",
            "protocol": "openai",
            "base_url": "https://api.example.com/v1",
            "api_key": fake_key,
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["code"] == 0
    assert body["data"]["api_key_hint"] == "****ab12"
    assert fake_key not in str(body)

    listed = client.get(
        "/api/v1/settings/providers",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert listed.status_code == 200
    assert listed.json()["data"][0]["api_key_hint"] == "****ab12"
    assert fake_key not in str(listed.json())

    test_conn = client.post(
        f"/api/v1/settings/providers/{body['data']['id']}/test",
        headers={"Authorization": f"Bearer {token}"},
        json={},
    )
    assert fake_key not in str(test_conn.json())


def test_worker_lists_providers_without_key_hint(client: TestClient, db_session: Session) -> None:
    admin_token = _admin_token(client, db_session, "prov_admin")
    client.post(
        "/api/v1/settings/providers",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "name": "Shared",
            "protocol": "openai",
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-worker-hidden",
        },
    )
    worker_token = _worker_token(client, db_session)
    listed = client.get(
        "/api/v1/settings/providers",
        headers={"Authorization": f"Bearer {worker_token}"},
    )
    assert listed.status_code == 200
    item = listed.json()["data"][0]
    assert "api_key_hint" not in item
    assert "sk-worker-hidden" not in str(listed.json())


def test_mineru_settings_masked(client: TestClient, db_session: Session) -> None:
    token = _admin_token(client, db_session, "settings_mineru")
    fake_token = "mineru-token-xy99"
    saved = client.put(
        "/api/v1/settings/mineru",
        headers={"Authorization": f"Bearer {token}"},
        json={"token": fake_token, "model_version": "pipeline"},
    )
    assert saved.status_code == 200
    data = saved.json()["data"]
    assert data["token_hint"] == "****xy99"
    assert fake_token not in str(saved.json())

    got = client.get(
        "/api/v1/settings/mineru",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert got.json()["data"]["token_hint"] == "****xy99"
    assert fake_token not in str(got.json())


def test_defaults_reject_dangling_model_ref(client: TestClient, db_session: Session) -> None:
    """P2-02：默认模型悬空引用在保存时拒绝。"""
    token = _admin_token(client, db_session, "defaults_dangling")
    bad = client.put(
        "/api/v1/settings/defaults",
        headers={"Authorization": f"Bearer {token}"},
        json={"plan_model": "missing-provider:missing-model"},
    )
    assert bad.status_code == 404
    assert bad.json()["code"] == 40403
