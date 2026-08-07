"""图片库与企业信息 API 契约测试。"""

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
from app.main import app
from app.models import Base
from app.domains.auth.enums import UserRole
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


def _token(client: TestClient) -> str:
    password = "password1"
    username = "worker_assets"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password, nickname="素材用户")
    finally:
        session.close()
    return login_token(client, username, password)


def test_gallery_crud_and_image_upload(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}

    empty = client.get("/api/v1/images/galleries", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["data"] == []

    created = client.post(
        "/api/v1/images/galleries",
        headers=headers,
        json={"name": "测试图库"},
    )
    assert created.status_code == 200
    gallery = created.json()["data"]
    gallery_id = gallery["id"]
    assert gallery["name"] == "测试图库"
    assert gallery["owner_nickname"] == "素材用户"

    renamed = client.patch(
        f"/api/v1/images/galleries/{gallery_id}",
        headers=headers,
        json={"name": "重命名图库"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["name"] == "重命名图库"

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    uploaded = client.post(
        f"/api/v1/images/galleries/{gallery_id}/images",
        headers=headers,
        files={"file": ("demo.png", png, "image/png")},
    )
    assert uploaded.status_code == 200
    image = uploaded.json()["data"]
    assert image["gallery_id"] == gallery_id
    assert image["status"] == "ready"
    assert image["url"].startswith("/files/galleries/")
    image_id = image["id"]

    listed = client.get(f"/api/v1/images/galleries/{gallery_id}/images", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["data"]) == 1

    deleted_img = client.delete(f"/api/v1/images/images/{image_id}", headers=headers)
    assert deleted_img.status_code == 200

    deleted_gallery = client.delete(f"/api/v1/images/galleries/{gallery_id}", headers=headers)
    assert deleted_gallery.status_code == 200

    after = client.get("/api/v1/images/galleries", headers=headers)
    assert after.json()["data"] == []


def test_enterprise_profile_get_put(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}

    initial = client.get("/api/v1/enterprise/profile", headers=headers)
    assert initial.status_code == 200
    body = initial.json()["data"]
    assert body["basic_json"] == {}
    assert body["personnel_json"] == []

    updated = client.put(
        "/api/v1/enterprise/profile",
        headers=headers,
        json={
            "basic_json": {"license": {"enterpriseName": "路润集团"}},
            "personnel_json": [{"id": "p1", "name": "张三"}],
        },
    )
    assert updated.status_code == 200
    data = updated.json()["data"]
    assert data["basic_json"]["license"]["enterpriseName"] == "路润集团"
    assert len(data["personnel_json"]) == 1

    again = client.get("/api/v1/enterprise/profile", headers=headers)
    assert again.json()["data"]["basic_json"]["license"]["enterpriseName"] == "路润集团"
