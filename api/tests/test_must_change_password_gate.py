"""强制改密：业务 API 须被后端门禁拦截。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    files_root = tmp_path / "files"
    files_root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()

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
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_must_change_password_blocks_projects(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = create_user(session, "force_pw", UserRole.WORKER.value, password="Passw0rd1")
        user.must_change_password = True
        session.commit()
    finally:
        session.close()

    token = login_token(client, "force_pw", "Passw0rd1")
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["must_change_password"] is True

    blocked = client.get("/api/v1/projects", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == 40314
