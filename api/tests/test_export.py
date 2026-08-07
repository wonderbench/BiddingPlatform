"""M6：DOCX 导出 Job。"""

from __future__ import annotations

import zipfile
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.export.handlers import handle_export_docx
from app.domains.jobs.models import Job
from app.main import app
from app.models import Base
from tests.test_chapters import _seed_outline_leaves, _token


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


def _db_session() -> Session:
    override = app.dependency_overrides[get_db]
    gen = override()
    return next(gen)


def test_export_docx_handler_writes_nonempty_docx(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "第一节正文。\n\n第二段说明。"},
    )

    started = client.post(f"/api/v1/projects/{project_id}/export", headers=headers)
    assert started.status_code == 200
    body = started.json()["data"]
    export_id = body["export_id"]
    job_id = body["job_id"]

    session = _db_session()
    try:
        job = session.get(Job, job_id)
        assert job is not None
        result = handle_export_docx(session, job)
        assert result["export_id"] == export_id
        out_path = Path(result["path"])
        assert out_path.is_file()
        assert out_path.stat().st_size > 0
        with zipfile.ZipFile(out_path) as zf:
            assert "word/document.xml" in zf.namelist()
    finally:
        session.close()

    status = client.get(f"/api/v1/exports/{export_id}", headers=headers)
    assert status.status_code == 200
    assert status.json()["data"]["status"] == "succeeded"
    assert status.json()["data"]["download_ready"] is True

    download = client.get(f"/api/v1/exports/{export_id}/download", headers=headers)
    assert download.status_code == 200
    assert (
        download.headers.get("content-type", "")
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
