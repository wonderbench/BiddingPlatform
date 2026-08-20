"""I1：章节图片引用同步、删除保护与导出缺图阻断。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import struct
import zipfile
import zlib
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.chapters.models import ChapterImageRef
from app.domains.export.handlers import handle_export_docx
from app.domains.jobs.models import Job
from app.main import app
from app.models import Base
from tests.test_chapters import _seed_outline_leaves, _token


def _tiny_png_bytes() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"\x00" + b"\x00\x00\x00"
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw))
    png += chunk(b"IEND", b"")
    return png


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


def _db_session() -> Session:
    override = app.dependency_overrides[get_db]
    gen = override()
    return next(gen)


def _upload_gallery_image(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    created = client.post(
        "/api/v1/images/galleries",
        headers=headers,
        json={"name": "引用测试图库"},
    )
    assert created.status_code == 200
    gallery_id = created.json()["data"]["id"]
    uploaded = client.post(
        f"/api/v1/images/galleries/{gallery_id}/images",
        headers=headers,
        files={"file": ("probe.png", _tiny_png_bytes(), "image/png")},
    )
    assert uploaded.status_code == 200
    image = uploaded.json()["data"]
    return gallery_id, image["id"]


def test_patch_syncs_image_refs_and_delete_returns_409(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    _gallery_id, image_id = _upload_gallery_image(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    md = f"前言\n\n![设备](/api/v1/images/images/{image_id}/file)\n\n后文。"
    patched = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": md, "expected_version": 1},
    )
    assert patched.status_code == 200

    session = _db_session()
    try:
        refs = list(
            session.scalars(
                select(ChapterImageRef).where(ChapterImageRef.chapter_id == chapter_id)
            ).all()
        )
        assert len(refs) == 1
        assert refs[0].image_id == image_id
        assert refs[0].alt == "设备"
    finally:
        session.close()

    refs_api = client.get(f"/api/v1/images/images/{image_id}/references", headers=headers)
    assert refs_api.status_code == 200
    assert len(refs_api.json()["data"]["items"]) == 1

    deleted = client.delete(f"/api/v1/images/images/{image_id}", headers=headers)
    assert deleted.status_code == 409
    body = deleted.json()
    assert body["code"] == 40987
    assert body["data"]["locations"]


def test_export_preflight_blocks_missing_image_and_placeholder_unlocks(
    client: TestClient,
) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    missing_id = "00000000-0000-4000-8000-000000000099"
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={
            "content_md": f"![缺失](/api/v1/images/images/{missing_id}/file)\n\n正文。",
            "expected_version": 1,
        },
    )

    pre = client.get(f"/api/v1/projects/{project_id}/export/preflight", headers=headers)
    assert pre.status_code == 200
    pre_data = pre.json()["data"]
    assert pre_data["can_export"] is False
    assert pre_data["image_issues"]
    assert pre_data["image_issues"][0]["reason"] == "missing"
    assert any(c["id"] == "images" and c["ok"] is False for c in pre_data["checks"])

    blocked = client.post(f"/api/v1/projects/{project_id}/export", headers=headers, json={})
    assert blocked.status_code == 400
    assert blocked.json()["code"] == 40073

    started = client.post(
        f"/api/v1/projects/{project_id}/export",
        headers=headers,
        json={"allow_image_placeholder": True},
    )
    assert started.status_code == 200
    assert started.json()["data"]["export_id"]


def test_export_docx_embeds_gallery_image_when_file_exists(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    _gallery_id, image_id = _upload_gallery_image(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={
            "content_md": f"前言。\n\n![试验](/api/v1/images/images/{image_id}/file)\n\n后文。",
            "expected_version": 1,
        },
    )

    started = client.post(f"/api/v1/projects/{project_id}/export", headers=headers, json={})
    assert started.status_code == 200
    export_id = started.json()["data"]["export_id"]
    job_id = started.json()["data"]["job_id"]

    session = _db_session()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_export_docx(session, job, ExecutionClaim.from_job(job))
        out_path = Path(result["path"])
        assert out_path.is_file()
        with zipfile.ZipFile(out_path) as zf:
            assert any(n.startswith("word/media/") for n in zf.namelist())
    finally:
        session.close()

    status = client.get(f"/api/v1/exports/{export_id}", headers=headers)
    assert status.json()["data"]["status"] == "succeeded"
