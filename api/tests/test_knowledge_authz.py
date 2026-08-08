"""知识库权限隔离与 viewer 写拦截。"""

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
from app.domains.knowledge import fts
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
    with engine.connect() as conn:
        fts.ensure_schema(conn)
        conn.commit()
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


def _login(client: TestClient, username: str, role: str) -> str:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, role, password="password1", nickname=username)
    finally:
        session.close()
    return login_token(client, username, "password1")


def test_viewer_cannot_upload_or_delete(client: TestClient) -> None:
    worker_headers = {
        "Authorization": f"Bearer {_login(client, 'kb_worker', UserRole.WORKER.value)}"
    }
    uploaded = client.post(
        "/api/v1/knowledge",
        headers=worker_headers,
        files={"file": ("a.md", b"# a\n", "text/markdown")},
    )
    assert uploaded.status_code == 200
    item_id = uploaded.json()["data"]["id"]

    viewer_headers = {
        "Authorization": f"Bearer {_login(client, 'kb_viewer', UserRole.VIEWER.value)}"
    }
    forbidden_upload = client.post(
        "/api/v1/knowledge",
        headers=viewer_headers,
        files={"file": ("b.md", b"# b\n", "text/markdown")},
    )
    assert forbidden_upload.status_code == 403

    forbidden_delete = client.delete(f"/api/v1/knowledge/{item_id}", headers=viewer_headers)
    assert forbidden_delete.status_code == 403

    # viewer 仍可读列表
    listed = client.get("/api/v1/knowledge", headers=viewer_headers)
    assert listed.status_code == 200


def test_cannot_delete_other_users_item(client: TestClient) -> None:
    a_headers = {"Authorization": f"Bearer {_login(client, 'kb_a', UserRole.WORKER.value)}"}
    uploaded = client.post(
        "/api/v1/knowledge",
        headers=a_headers,
        files={"file": ("a.md", b"# a\n", "text/markdown")},
    )
    item_id = uploaded.json()["data"]["id"]

    b_headers = {"Authorization": f"Bearer {_login(client, 'kb_b', UserRole.WORKER.value)}"}
    deleted = client.delete(f"/api/v1/knowledge/{item_id}", headers=b_headers)
    assert deleted.status_code == 404

    still = client.get("/api/v1/knowledge", headers=a_headers)
    assert len(still.json()["data"]) == 1
