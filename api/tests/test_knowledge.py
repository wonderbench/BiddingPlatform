"""M7：知识库上传/列表/删除。"""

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
from app.domains.knowledge import fts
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


def _token(client: TestClient) -> str:
    password = "password1"
    username = "worker_knowledge"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password, nickname="知识库用户")
    finally:
        session.close()
    return login_token(client, username, password)


def test_knowledge_upload_list_delete(client: TestClient, tmp_path: Path) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}

    empty = client.get("/api/v1/knowledge", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["data"] == []

    content = "# 资质\n内容".encode("utf-8")
    uploaded = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={"file": ("企业资质说明.md", content, "text/markdown")},
    )
    assert uploaded.status_code == 200
    item = uploaded.json()["data"]
    assert item["title"] == "企业资质说明"
    assert item["status"] == "ready"
    assert item["size"] == len(content)
    assert item["file_ext"] == "md"
    item_id = item["id"]

    listed = client.get("/api/v1/knowledge", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["data"]) == 1

    # 文件应落在 knowledge/{user_id}/
    files_root = Path(get_settings().FILES_ROOT)
    matches = list(files_root.glob(f"knowledge/*/{item_id}_*"))
    assert len(matches) == 1
    assert matches[0].is_file()

    bad = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={"file": ("x.xlsx", b"not-allowed", "application/octet-stream")},
    )
    assert bad.status_code == 400

    # docx 允许上传，进入 processing 并排队 parse_knowledge
    docx = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={
            "file": (
                "方案.docx",
                b"PK\x03\x04fake-docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert docx.status_code == 200
    assert docx.json()["data"]["status"] == "processing"
    assert docx.json()["data"]["file_ext"] == "docx"
    docx_id = docx.json()["data"]["id"]

    deleted = client.delete(f"/api/v1/knowledge/{item_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["data"] is None
    assert not matches[0].exists()

    deleted_docx = client.delete(f"/api/v1/knowledge/{docx_id}", headers=headers)
    assert deleted_docx.status_code == 200

    after = client.get("/api/v1/knowledge", headers=headers)
    assert after.json()["data"] == []


def test_reject_doc_extension(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    bad = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={"file": ("旧稿.doc", b"OLE", "application/msword")},
    )
    assert bad.status_code == 400
    assert ".doc" in bad.json()["message"]


def test_knowledge_preview_and_reparse_text(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    content = "# 预览标题\n\n正文段落。".encode("utf-8")
    uploaded = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={"file": ("预览资料.md", content, "text/markdown")},
    )
    assert uploaded.status_code == 200
    item_id = uploaded.json()["data"]["id"]

    preview = client.get(f"/api/v1/knowledge/{item_id}/content", headers=headers)
    assert preview.status_code == 200
    body = preview.json()["data"]
    assert "正文段落" in body["content"]
    assert body["title"] == "预览资料"

    reparsed = client.post(f"/api/v1/knowledge/{item_id}/reparse", headers=headers)
    assert reparsed.status_code == 200
    assert reparsed.json()["data"]["status"] == "ready"


def test_patch_me_nickname(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["nickname"] == "知识库用户"

    patched = client.patch("/api/v1/auth/me", headers=headers, json={"nickname": "新昵称"})
    assert patched.status_code == 200
    assert patched.json()["data"]["nickname"] == "新昵称"

    again = client.get("/api/v1/auth/me", headers=headers)
    assert again.json()["data"]["nickname"] == "新昵称"
