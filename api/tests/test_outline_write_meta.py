"""outline_nodes.write_meta_json 保存往返。"""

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


def _token(client: TestClient) -> str:
    password = "Passw0rd1"
    username = "worker_write_meta"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def _seed_to_outline(client: TestClient, headers: dict[str, str]) -> str:
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "write_meta 样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "道路养护", "summary": "一年期养护服务"},
            "markdown_text": "# 招标\n\n## 评分\n质量保证（6分）",
            "expected_revision": 1,
        },
    )
    client.post(
        f"/api/v1/projects/{project_id}/parse-result/confirm",
        headers=headers,
        json={"acknowledge_empty_scores": True},
    )
    client.put(
        f"/api/v1/projects/{project_id}/plan",
        headers=headers,
        json={"content_md": "规划摘要", "expected_revision": 1},
    )
    client.post(f"/api/v1/projects/{project_id}/plan/confirm", headers=headers, json={"acknowledge_plan_override": True})
    return project_id


@pytest.mark.parametrize(
    ("write_meta", "expected_meta"),
    [
        (
            {
                "chart": True,
                "table": False,
                "image": True,
                "paragraph_mode": "titled",
                "writing_style": "data",
                "direction": "突出响应时限",
                "require": "引用评分项",
                "knowledge_ids": ["kb-1", "kb-2"],
            },
            # 整树 PUT 剥离 knowledge_ids，策略改走专用端点，避免覆盖策略表
            {
                "chart": True,
                "table": False,
                "image": True,
                "paragraph_mode": "titled",
                "writing_style": "data",
                "direction": "突出响应时限",
                "require": "引用评分项",
            },
        ),
        (
            {
                "chart": False,
                "table": True,
                "image": False,
                "paragraph_mode": "plain",
                "writing_style": "concise",
                "direction": "",
                "require": "",
                "knowledge_ids": [],
            },
            {
                "chart": False,
                "table": True,
                "image": False,
                "paragraph_mode": "plain",
                "writing_style": "concise",
                "direction": "",
                "require": "",
            },
        ),
        (None, None),
    ],
)
def test_outline_write_meta_roundtrip(
    client: TestClient,
    write_meta: dict | None,
    expected_meta: dict | None,
) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id = _seed_to_outline(client, headers)
    leaf_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    put = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [
                {
                    "id": "11111111-2222-3333-4444-555555555555",
                    "title": "第一章",
                    "level": 1,
                    "target_words": 0,
                    "sort": 0,
                },
                {
                    "id": leaf_id,
                    "parent_id": "11111111-2222-3333-4444-555555555555",
                    "title": "第一节",
                    "level": 2,
                    "target_words": 1200,
                    "sort": 1,
                    "write_meta": write_meta,
                },
            ],
            "expected_revision": 1,
        },
    )
    assert put.status_code == 200

    got = client.get(f"/api/v1/projects/{project_id}/outline", headers=headers)
    assert got.status_code == 200
    roots = got.json()["data"]["nodes"]
    assert len(roots) == 1
    kids = roots[0].get("children") or []
    assert len(kids) == 1
    assert kids[0]["id"] == leaf_id
    assert kids[0].get("write_meta") == expected_meta
