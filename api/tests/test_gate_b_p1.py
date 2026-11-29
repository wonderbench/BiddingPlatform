"""Gate B / P1：viewer 章节只读、撰写门禁、Anthropic 服务商创建、导出图库断言。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.export.handlers import _make_gallery_image_resolver
from app.domains.images.enums import GalleryScope
from app.domains.images.models import GalleryImage, ImageGallery
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token
from tests.test_chapters import _seed_outline_leaves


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


def _worker_headers(client: TestClient, username: str = "gate_b_worker") -> dict[str, str]:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password="Passw0rd1")
    finally:
        session.close()
    return {"Authorization": f"Bearer {login_token(client, username, 'Passw0rd1')}"}


def test_viewer_can_list_chapters_without_write(client: TestClient) -> None:
    worker = _worker_headers(client, "gate_b_owner")
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, worker)

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "gate_b_viewer", UserRole.VIEWER.value, password="Passw0rd1")
    finally:
        session.close()
    viewer = {"Authorization": f"Bearer {login_token(client, 'gate_b_viewer', 'Passw0rd1')}"}

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=viewer)
    assert listed.status_code == 200
    chapters = listed.json()["data"]["chapters"]
    assert len(chapters) == 1
    assert chapters[0]["outline_node_id"] == leaf_id


def test_write_gate_blocks_before_outline_confirm(client: TestClient) -> None:
    """目录已落库但未确认进入 WRITE 时，不可启动正式撰写。"""
    headers = _worker_headers(client, "gate_b_write")
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "门禁", "biz_type": "道路工程"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={"overview": {"title": "养护"}, "markdown_text": "# 招标"},
    )
    client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要"},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})
    # 仅保存目录，不 confirm → 停留 OUTLINE，目录行已存在
    client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={"nodes": [{"title": "第一章", "level": 1, "target_words": 800, "sort": 0}]},
    )

    blocked = client.post(
        f"/api/v1/projects/{project_id}/chapters/write",
        headers=headers,
        json={},
    )
    assert blocked.status_code == 400
    assert blocked.json()["code"] == 40061

    # GET 不隐式 ensure：确认前章节仍为空
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["data"]["chapters"] == []


def test_create_anthropic_provider(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "gate_b_admin", UserRole.ADMIN.value, password="Passw0rd1")
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(client, 'gate_b_admin', 'Passw0rd1')}"}
    resp = client.post(
        "/api/v1/settings/providers",
        headers=headers,
        json={
            "name": "Anthropic 原生",
            "protocol": "anthropic",
            "base_url": "https://api.anthropic.com",
            "api_key": "sk-ant-test",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["protocol"] == "anthropic"


def test_export_gallery_resolver_denies_foreign_private(client: TestClient) -> None:
    files_root: Path = client.files_root  # type: ignore[attr-defined]
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        owner = create_user(session, "img_owner", UserRole.WORKER.value, password="Passw0rd1")
        stranger = create_user(session, "img_stranger", UserRole.WORKER.value, password="Passw0rd1")
        gallery = ImageGallery(
            id=str(uuid4()),
            user_id=owner.id,
            name="私有库",
            scope=GalleryScope.USER.value,
        )
        session.add(gallery)
        rel = f"images/{owner.id}/secret.png"
        abs_path = files_root / rel
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(b"png")
        image = GalleryImage(
            id=str(uuid4()),
            gallery_id=gallery.id,
            user_id=owner.id,
            name="secret.png",
            path=rel,
            size=3,
            status="ready",
        )
        session.add(image)
        session.commit()
        image_id = image.id
        stranger_id = stranger.id
    finally:
        session.close()

    session = factory()
    try:
        actor = session.get(User, stranger_id)
        assert actor is not None
        resolve = _make_gallery_image_resolver(session, files_root, actor)
        url = f"/api/v1/images/images/{image_id}/file"
        assert resolve(url) is None
    finally:
        session.close()
