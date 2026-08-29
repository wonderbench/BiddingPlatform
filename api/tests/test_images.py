"""I1：章节图片引用同步、删除保护与导出缺图阻断。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import struct
import zipfile
import zlib
from hashlib import sha256
from io import BytesIO
from uuid import uuid4
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.domains.chapters.models import ChapterImageRef
from app.domains.images.diagram_service import DiagramService
from app.domains.images.models import DiagramIdempotencyKey, DiagramProject, GalleryImage, ImageGallery
from app.domains.export.handlers import handle_export_docx
from app.domains.jobs.models import Job
from app.main import app
from app.models import Base
from tests.test_chapters import _seed_outline_leaves, _token
from tests.auth_helpers import create_user, login_token
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User


def _tiny_png_bytes(pixel: bytes = b"\x00\x00\x00") -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"\x00" + pixel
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


def _create_diagram(client: TestClient, headers: dict[str, str], source: str) -> dict:
    created = client.post(
        "/api/v1/images/diagram-projects", headers=headers, json={"name": "施工流程"}
    )
    assert created.status_code == 200
    project = created.json()["data"]
    saved = client.put(
        f"/api/v1/images/diagram-projects/{project['id']}/source",
        headers=headers,
        json={"source": source, "expected_version": 0},
    )
    assert saved.status_code == 200
    return client.get(
        f"/api/v1/images/diagram-projects/{project['id']}", headers=headers
    ).json()["data"]


def test_diagram_source_cas_directive_and_hash_status(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    created = client.post("/api/v1/images/diagram-projects", headers=headers, json={"name": "流程"})
    project_id = created.json()["data"]["id"]
    rejected = client.put(
        f"/api/v1/images/diagram-projects/{project_id}/source",
        headers=headers,
        json={"source": "%% { init: {'theme':'dark'} } %%\nflowchart TD\nA-->B", "expected_version": 0},
    )
    assert rejected.status_code == 400
    assert rejected.json()["code"] == 40088

    first = client.put(
        f"/api/v1/images/diagram-projects/{project_id}/source",
        headers=headers,
        json={"source": "flowchart TD\nA-->B", "expected_version": 0},
    )
    assert first.status_code == 200
    stale = client.put(
        f"/api/v1/images/diagram-projects/{project_id}/source",
        headers=headers,
        json={"source": "flowchart TD\nA-->C", "expected_version": 0},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == 40988
    current = client.get(f"/api/v1/images/diagram-projects/{project_id}", headers=headers)
    assert current.json()["data"]["source"] == "flowchart TD\nA-->B"


@pytest.mark.parametrize(
    "source",
    [
        "---\ntitle: x\n---\nflowchart TD\nA-->B",
        "%%{init: {'theme':'dark'}}%%\nflowchart TD\nA-->B",
        "flowchart TD\nA[https://example.com]-->B",
        "sequenceDiagram\nA->>B: test",
        "flowchart TD\n" + "A" * 50_000,
        "flowchart TD\n" + "\n".join(f"N{i}-->N{i + 1}" for i in range(81)),
        "flowchart TD\n" + "\n".join(f"节点{i}-->节点{i + 1}" for i in range(81)),
        "flowchart TD\n" + "\n".join(f"孤立{i}" for i in range(81)),
    ],
    ids=[
        "frontmatter",
        "directive",
        "external",
        "diagram-kind",
        "oversize",
        "node-limit",
        "unicode-node-limit",
        "bare-node-limit",
    ],
)
def test_diagram_source_security_contract(client: TestClient, source: str) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = client.post(
        "/api/v1/images/diagram-projects", headers=headers, json={"name": "安全校验"}
    ).json()["data"]["id"]
    response = client.put(
        f"/api/v1/images/diagram-projects/{project_id}/source",
        headers=headers,
        json={"source": source, "expected_version": 0},
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40088


def test_diagram_publish_uses_monotonic_versions_and_blocks_aba(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    gallery_id, probe_image_id = _upload_gallery_image(client, headers)
    client.delete(f"/api/v1/images/images/{probe_image_id}", headers=headers)
    published = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers={**headers, "Idempotency-Key": "publish-1"},
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert published.status_code == 200, published.text
    data = published.json()["data"]
    assert data["project"]["status"] == "published"
    assert data["project"]["publish_version"] == 1
    assert data["image"]["content_version"] == 1
    image_id = data["image"]["id"]

    deleted = client.delete(f"/api/v1/images/images/{image_id}", headers=headers)
    assert deleted.status_code == 200
    detached = client.get(f"/api/v1/images/diagram-projects/{project['id']}", headers=headers).json()["data"]
    assert detached["status"] == "draft"
    assert detached["publish_version"] == 2
    aba = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert aba.status_code == 409
    assert aba.json()["code"] == 40988


def test_diagram_same_source_save_stays_published_and_idempotency_is_fingerprinted(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    source = "flowchart LR\nA-->B"
    project = _create_diagram(client, headers, source)
    gallery_id, probe_image_id = _upload_gallery_image(client, headers)
    client.delete(f"/api/v1/images/images/{probe_image_id}", headers=headers)
    form = {
        "gallery_id": gallery_id,
        "expected_source_version": 1,
        "expected_publish_version": 0,
        "expected_content_version": 0,
    }
    first = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers={**headers, "Idempotency-Key": "fixed-key"},
        data=form,
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert first.status_code == 200
    repeated = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers={**headers, "Idempotency-Key": "fixed-key"},
        data=form,
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"]["image"]["id"] == first.json()["data"]["image"]["id"]
    mismatched = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers={**headers, "Idempotency-Key": "fixed-key"},
        data=form,
        files={"file": ("diagram.png", _tiny_png_bytes(b"\xff\x00\x00"), "image/png")},
    )
    assert mismatched.status_code == 409
    assert mismatched.json()["code"] == 40991

    natural = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data=form,
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert natural.status_code == 200
    assert natural.json()["data"]["image"]["id"] == first.json()["data"]["image"]["id"]
    fresh = client.get(f"/api/v1/images/diagram-projects/{project['id']}", headers=headers).json()["data"]
    session = _db_session()
    try:
        session.add(
            DiagramIdempotencyKey(
                id=str(uuid4()),
                user_id=fresh["user_id"],
                project_id=project["id"],
                key="pending-key",
                fingerprint=sha256(
                    f"{gallery_id}|1|{fresh['source_sha256']}|{sha256(_tiny_png_bytes()).hexdigest()}".encode()
                ).hexdigest(),
                status="pending",
            )
        )
        session.commit()
    finally:
        session.close()
    pending = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers={**headers, "Idempotency-Key": "pending-key"},
        data=form,
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert pending.status_code == 409
    assert pending.json()["code"] == 40992
    saved = client.put(
        f"/api/v1/images/diagram-projects/{project['id']}/source",
        headers=headers,
        json={"source": source, "expected_version": 1},
    )
    assert saved.status_code == 200
    assert saved.json()["data"]["status"] == "published"


def test_blank_diagram_can_save_but_cannot_publish(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "")
    gallery_id, _image_id = _upload_gallery_image(client, headers)
    response = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40090


def test_diagram_publish_rejects_non_png_payload(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    gallery_id, image_id = _upload_gallery_image(client, headers)
    client.delete(f"/api/v1/images/images/{image_id}", headers=headers)
    response = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("fake.png", b"not-a-png", "image/png")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40089


def test_diagram_publish_rejects_png_dimensions_before_decode(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    gallery_id, image_id = _upload_gallery_image(client, headers)
    client.delete(f"/api/v1/images/images/{image_id}", headers=headers)
    buffer = BytesIO()
    Image.new("RGB", (2401, 1)).save(buffer, format="PNG")

    response = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("wide.png", buffer.getvalue(), "image/png")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40089


def test_diagram_worker_cross_owner_is_404_and_viewer_is_read_only(client: TestClient) -> None:
    owner_headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, owner_headers, "flowchart TD\nA-->B")
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "other_diagram_worker", UserRole.WORKER.value, password="Passw0rd1")
        create_user(session, "diagram_viewer", UserRole.VIEWER.value, password="Passw0rd1")
    finally:
        session.close()
    other = {"Authorization": f"Bearer {login_token(client, 'other_diagram_worker', 'Passw0rd1')}"}
    viewer = {"Authorization": f"Bearer {login_token(client, 'diagram_viewer', 'Passw0rd1')}"}
    hidden = client.get(f"/api/v1/images/diagram-projects/{project['id']}", headers=other)
    assert hidden.status_code == 404
    visible = client.get(f"/api/v1/images/diagram-projects/{project['id']}", headers=viewer)
    assert visible.status_code == 200
    denied = client.patch(
        f"/api/v1/images/diagram-projects/{project['id']}", headers=viewer, json={"name": "不可改"}
    )
    assert denied.status_code == 403


def test_diagram_list_is_paginated_and_rename_returns_list_item(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    for index in range(3):
        created = client.post(
            "/api/v1/images/diagram-projects",
            headers=headers,
            json={"name": f"流程-{index}"},
        )
        assert created.status_code == 200

    listed = client.get(
        "/api/v1/images/diagram-projects?limit=2&offset=1", headers=headers
    )
    assert listed.status_code == 200
    assert listed.json()["data"]["total"] == 3
    assert len(listed.json()["data"]["items"]) == 2

    project_id = listed.json()["data"]["items"][0]["id"]
    renamed = client.patch(
        f"/api/v1/images/diagram-projects/{project_id}",
        headers=headers,
        json={"name": "新名称"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["name"] == "新名称"
    assert "source" not in renamed.json()["data"]
    assert "user_id" not in renamed.json()["data"]


def test_diagram_publish_to_owned_system_gallery_is_read_only(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    session = _db_session()
    try:
        system_gallery = ImageGallery(
            id=str(uuid4()),
            user_id=None,
            name="系统图库",
            scope="system",
        )
        session.add(system_gallery)
        session.commit()
        gallery_id = system_gallery.id
    finally:
        session.close()

    response = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert response.status_code == 403
    assert response.json()["code"] == 40385


def test_delete_gallery_detaches_incomplete_diagram_association(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    gallery_id, probe_image_id = _upload_gallery_image(client, headers)
    client.delete(f"/api/v1/images/images/{probe_image_id}", headers=headers)
    published = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    )
    assert published.status_code == 200

    session = _db_session()
    try:
        row = session.get(DiagramProject, project["id"])
        assert row is not None
        row.published_image_id = None
        session.commit()
    finally:
        session.close()

    deleted = client.delete(f"/api/v1/images/galleries/{gallery_id}", headers=headers)
    assert deleted.status_code == 200
    detached = client.get(
        f"/api/v1/images/diagram-projects/{project['id']}", headers=headers
    ).json()["data"]
    assert detached["published_gallery_id"] is None
    assert detached["published_source_version"] is None
    assert detached["source_sha256"] is not None
    assert detached["publish_version"] == 2


def test_delete_diagram_removes_all_versioned_source_files(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    source_dir = client.files_root / "diagrams" / project["user_id"] / project["id"]  # type: ignore[attr-defined]
    orphan = source_dir / "orphan.mmd"
    orphan.write_text("old", encoding="utf-8")

    deleted = client.delete(
        f"/api/v1/images/diagram-projects/{project['id']}", headers=headers
    )
    assert deleted.status_code == 200
    assert not source_dir.exists()


def test_deleting_diagram_keeps_published_png(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project = _create_diagram(client, headers, "flowchart TD\nA-->B")
    gallery_id, probe_image_id = _upload_gallery_image(client, headers)
    client.delete(f"/api/v1/images/images/{probe_image_id}", headers=headers)
    published = client.post(
        f"/api/v1/images/diagram-projects/{project['id']}/publish",
        headers=headers,
        data={
            "gallery_id": gallery_id,
            "expected_source_version": 1,
            "expected_publish_version": 0,
            "expected_content_version": 0,
        },
        files={"file": ("diagram.png", _tiny_png_bytes(), "image/png")},
    ).json()["data"]
    image_id = published["image"]["id"]
    deleted = client.delete(f"/api/v1/images/diagram-projects/{project['id']}", headers=headers)
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/images/images/{image_id}/file", headers=headers).status_code == 200


def test_concurrent_publish_with_different_keys_only_one_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files_root = tmp_path / "concurrent-files"
    source_rel = "diagrams/owner/project/1_source.mmd"
    source = "flowchart TD\nA-->B"
    source_file = files_root / source_rel
    source_file.parent.mkdir(parents=True)
    source_file.write_text(source, encoding="utf-8")
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()
    engine = create_engine(
        f"sqlite:///{tmp_path / 'concurrent.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    seed = factory()
    try:
        owner = create_user(seed, "concurrent_owner", UserRole.WORKER.value, password="Passw0rd1")
        gallery = ImageGallery(id="gallery", user_id=owner.id, name="并发图库", scope="user")
        project = DiagramProject(
            id="project",
            user_id=owner.id,
            name="并发流程图",
            source_path=source_rel,
            source_version=1,
            source_sha256=sha256(source.encode()).hexdigest(),
        )
        seed.add_all([gallery, project])
        seed.commit()
        owner_id = owner.id
    finally:
        seed.close()

    barrier = Barrier(2)
    original_claim = DiagramService._claim_idempotency

    def synchronized_claim(self, user, row, key, fingerprint):  # type: ignore[no-untyped-def]
        result = original_claim(self, user, row, key, fingerprint)
        barrier.wait(timeout=10)
        return result

    monkeypatch.setattr(DiagramService, "_claim_idempotency", synchronized_claim)

    def run(key: str, pixel: bytes) -> int:
        session = factory()
        try:
            owner = session.get(User, owner_id)
            assert owner is not None
            DiagramService(session).publish(
                owner,
                "project",
                gallery_id="gallery",
                expected_source_version=1,
                expected_publish_version=0,
                expected_content_version=0,
                content=_tiny_png_bytes(pixel),
                idempotency_key=key,
            )
            return 0
        except AppError as exc:
            return exc.code
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda args: run(*args), [("key-a", b"\x00\x00\x00"), ("key-b", b"\xff\x00\x00")]))
    assert sorted(results) == [0, 40988]
    check = factory()
    try:
        assert check.get(DiagramProject, "project").publish_version == 1  # type: ignore[union-attr]
        assert len(list(check.scalars(select(GalleryImage)).all())) == 1
    finally:
        check.close()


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
