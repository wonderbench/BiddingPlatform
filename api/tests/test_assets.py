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
from app.domains.images.seed import scan_and_register_system_gallery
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
        test_client.files_root = files_root  # type: ignore[attr-defined]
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
    assert gallery["scope"] == "user"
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
    assert image["category"] is None
    assert image["name"] == "demo"
    assert image["url"].startswith("/api/v1/images/images/")
    assert image["url"].endswith("/file?v=1")
    image_id = image["id"]

    # 鉴权下载成功；无 token 不可读
    file_ok = client.get(f"/api/v1/images/images/{image_id}/file", headers=headers)
    assert file_ok.status_code == 200
    assert file_ok.content.startswith(b"\x89PNG")
    anon = client.get(f"/api/v1/images/images/{image_id}/file")
    assert anon.status_code == 401

    # 公开静态路径已拆除
    static = client.get("/files/galleries/should-not-exist.png")
    assert static.status_code == 404

    listed = client.get(f"/api/v1/images/galleries/{gallery_id}/images", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["data"]) == 1

    deleted_img = client.delete(f"/api/v1/images/images/{image_id}", headers=headers)
    assert deleted_img.status_code == 200

    deleted_gallery = client.delete(f"/api/v1/images/galleries/{gallery_id}", headers=headers)
    assert deleted_gallery.status_code == 200

    after = client.get("/api/v1/images/galleries", headers=headers)
    assert after.json()["data"] == []


def test_system_gallery_seed_search_and_readonly(client: TestClient) -> None:
    files_root: Path = client.files_root  # type: ignore[attr-defined]
    asphalt = files_root / "galleries" / "_system" / "沥青"
    cement = files_root / "galleries" / "_system" / "水泥"
    asphalt.mkdir(parents=True)
    cement.mkdir(parents=True)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    (asphalt / "针入度仪.png").write_bytes(png)
    (asphalt / "延度仪.png").write_bytes(png)
    (cement / "维卡仪.png").write_bytes(png)

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        stats1 = scan_and_register_system_gallery(session)
        session.commit()
        assert stats1["created"] == 3
        stats2 = scan_and_register_system_gallery(session)
        session.commit()
        assert stats2["skipped"] == 3
        assert stats2["created"] == 0
    finally:
        session.close()

    headers = {"Authorization": f"Bearer {_token(client)}"}
    galleries = client.get("/api/v1/images/galleries", headers=headers)
    assert galleries.status_code == 200
    rows = galleries.json()["data"]
    assert len(rows) == 1
    assert rows[0]["scope"] == "system"
    assert rows[0]["name"] == "系统图库"
    gallery_id = rows[0]["id"]

    # 名称检索
    hit = client.get(
        f"/api/v1/images/galleries/{gallery_id}/images",
        headers=headers,
        params={"q": "针入度"},
    )
    assert hit.status_code == 200
    hit_data = hit.json()["data"]
    assert len(hit_data) == 1
    assert hit_data[0]["name"] == "针入度仪"
    assert hit_data[0]["category"] == "沥青"

    # 分类筛选
    cat = client.get(
        f"/api/v1/images/galleries/{gallery_id}/images",
        headers=headers,
        params={"category": "水泥"},
    )
    assert cat.status_code == 200
    cat_data = cat.json()["data"]
    assert len(cat_data) == 1
    assert cat_data[0]["name"] == "维卡仪"

    # 系统图库只读
    forbidden = client.post(
        f"/api/v1/images/galleries/{gallery_id}/images",
        headers=headers,
        files={"file": ("x.png", png, "image/png")},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == 40385

    rename_forbidden = client.patch(
        f"/api/v1/images/galleries/{gallery_id}",
        headers=headers,
        json={"name": "改名"},
    )
    assert rename_forbidden.status_code == 403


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


def test_enterprise_asset_requires_auth(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    uploaded = client.post(
        "/api/v1/enterprise/profile/assets",
        headers=headers,
        files={"file": ("logo.png", png, "image/png")},
        data={"field": "logo"},
    )
    assert uploaded.status_code == 200
    data = uploaded.json()["data"]
    assert data["url"].startswith("/api/v1/enterprise/assets/file?")
    assert data["path"].startswith("enterprise/")

    ok = client.get(data["url"], headers=headers)
    assert ok.status_code == 200
    assert ok.content.startswith(b"\x89PNG")

    anon = client.get(data["url"])
    assert anon.status_code == 401

    static = client.get("/files/enterprise/x.png")
    assert static.status_code == 404
