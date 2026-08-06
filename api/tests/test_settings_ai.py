"""AI 设置 API：密钥脱敏与归属。"""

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


def _register_and_token(client: TestClient, phone: str = "13900139001") -> str:
    password = "Passw0rd1"
    client.post(
        "/api/v1/auth/register",
        json={"phone": phone, "password": password},
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"phone": phone, "password": password},
    )
    return login.json()["data"]["access_token"]


def test_provider_create_lists_masked_key(client: TestClient) -> None:
    token = _register_and_token(client)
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


def test_mineru_settings_masked(client: TestClient) -> None:
    token = _register_and_token(client, phone="13900139002")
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
