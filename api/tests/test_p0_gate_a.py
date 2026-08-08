"""P0 Gate A：项目步骤不可伪造、密钥门禁、schema revision。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.core.schema_revision import (
    assert_runtime_secrets,
    assert_schema_at_head,
    alembic_head_revision,
)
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


def test_create_ignores_client_current_step(client: TestClient, db_session: Session) -> None:
    user = create_user(db_session, "worker_step", UserRole.WORKER.value)
    token = login_token(client, user.username)
    # OpenAPI 已移除字段；多余字段应被忽略，服务端固定 extract
    created = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "title": "跳步探测",
            "biz_type": "道路工程",
            "current_step": "export",
            "parse_status": "succeeded",
        },
    )
    assert created.status_code == 200
    data = created.json()["data"]
    assert data["current_step"] == "extract"
    assert data["parse_status"] is None


def test_patch_cannot_set_workflow_fields(client: TestClient, db_session: Session) -> None:
    user = create_user(db_session, "worker_patch", UserRole.WORKER.value)
    token = login_token(client, user.username)
    created = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "门禁", "biz_type": "道路工程"},
    )
    project_id = created.json()["data"]["id"]
    patched = client.patch(
        f"/api/v1/projects/{project_id}",
        headers={"Authorization": f"Bearer {token}"},
        json={"current_step": "write", "parse_status": "manual", "title": "门禁改名"},
    )
    assert patched.status_code == 200
    data = patched.json()["data"]
    assert data["title"] == "门禁改名"
    assert data["current_step"] == "extract"
    assert data["parse_status"] is None


def test_runtime_secrets_reject_default_in_prod() -> None:
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        assert_runtime_secrets(
            app_env="prod",
            secret_key="dev-only-change-me-bidding-platform-32b",
            credential_key="another-prod-credential-key-32bytes!!",
        )
    with pytest.raises(RuntimeError, match="分离"):
        assert_runtime_secrets(
            app_env="prod",
            secret_key="prod-secret-key-must-be-long-enough-01",
            credential_key="prod-secret-key-must-be-long-enough-01",
        )
    assert_runtime_secrets(
        app_env="dev",
        secret_key="dev-only-change-me-bidding-platform-32b",
        credential_key="dev-only-change-me-bidding-platform-32b",
    )


def test_schema_revision_mismatch_raises(tmp_path: Path) -> None:
    db_path = tmp_path / "drift.db"
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        )
        conn.exec_driver_sql("INSERT INTO alembic_version (version_num) VALUES ('m25_export_options')")
    head = alembic_head_revision()
    assert head != "m25_export_options"
    with pytest.raises(RuntimeError, match="revision 落后"):
        assert_schema_at_head(engine, enabled=True)
