"""M5：目录叶子章节与手动保存（不依赖真实 LLM）。"""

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
    password = "Passw0rd1"
    username = "worker_chapters"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def _seed_outline_leaves(client: TestClient, headers: dict[str, str]) -> tuple[str, str, str]:
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "M5 样例", "biz_type": "工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={"overview": {"title": "养护"}, "markdown_text": "# 招标"},
    )
    client.post(f"/api/v1/projects/{project_id}/parse-result/confirm", headers=headers, json={})
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要"},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={})

    parent = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"title": "第一章", "level": 1, "target_words": 2000, "sort": 0},
            ]
        },
    )
    parent_id = parent.json()["data"]["nodes"][0]["id"]

    with_child = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {"id": parent_id, "title": "第一章", "level": 1, "target_words": 2000, "sort": 0},
                {
                    "title": "第一节 质量",
                    "level": 2,
                    "target_words": 800,
                    "sort": 1,
                    "parent_id": parent_id,
                },
            ]
        },
    )
    leaf_id = with_child.json()["data"]["nodes"][0]["children"][0]["id"]
    client.post(f"/api/v1/projects/{project_id}/outline/confirm", headers=headers, json={})
    return project_id, parent_id, leaf_id


def test_ensure_chapters_and_patch_without_llm(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)

    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    assert listed.status_code == 200
    chapters = listed.json()["data"]["chapters"]
    assert len(chapters) == 1
    assert chapters[0]["outline_node_id"] == leaf_id
    assert chapters[0]["status"] == "empty"

    chapter_id = chapters[0]["id"]
    patched = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={"content_md": "## 质量保障\n\n人工撰写段落。"},
    )
    assert patched.status_code == 200
    body = patched.json()["data"]
    assert "质量保障" in body["content_md"]
    assert body["status"] == "draft"
    assert body["version"] >= 2
