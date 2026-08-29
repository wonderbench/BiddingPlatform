"""R0-C 响应契约 + Q1–Q4 最小切片。"""

from __future__ import annotations

import json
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
from app.domains.parse.models import ParseResult
from app.domains.projects.models import Project
from app.main import app
from app.models import Base
from tests.auth_helpers import create_user, login_token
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


def test_login_openapi_binds_response_schema() -> None:
    spec = app.openapi()
    login = spec["paths"]["/api/v1/auth/login"]["post"]["responses"]["200"]
    schema = login["content"]["application/json"]["schema"]
    assert "$ref" in schema or "properties" in schema


def test_parse_confirm_bootstraps_confirmed_facts(client: TestClient) -> None:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        user = create_user(session, "fact_user", UserRole.WORKER.value)
        pid = str(uuid4())
        session.add(
            Project(
                id=pid,
                user_id=user.id,
                title="事实表",
                biz_type="道路工程",
                current_step="extract",
            )
        )
        session.add(
            ParseResult(
                project_id=pid,
                overview_json=json.dumps(
                    {
                        "title": "黄埭养护",
                        "summary": "道路养护服务",
                        "facts": {
                            "project_name": "黄埭养护",
                            "project_no": "HD-2026-01",
                            "purchaser": "相城区财政局",
                        },
                    },
                    ensure_ascii=False,
                ),
                scores_json='[{"id":"s1","name":"方案","points":10}]',
                veto_json="[]",
                quality_json="{}",
                markdown_path=None,
            )
        )
        session.commit()
        username = user.username
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(client, username)}"}
    resp = client.post(f"/api/v1/projects/{pid}/parse-result/confirm", headers=headers)
    assert resp.status_code == 200, resp.text
    listed = client.get(f"/api/v1/projects/{pid}/facts", headers=headers)
    assert listed.status_code == 200
    keys = {i["fact_key"]: i for i in listed.json()["data"]["items"]}
    assert keys["project_no"]["fact_value"] == "HD-2026-01"
    assert keys["project_no"]["status"] == "confirmed"


def test_import_proposal_locks_matching_leaf(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    title = listed.json()["data"]["chapters"][0]["title"]
    md = f"# {title}\n\n锁定原文段落。\n\n# 未匹配的附录\n\n待处理。"
    resp = client.post(
        f"/api/v1/projects/{project_id}/chapters/import-proposal",
        headers=headers,
        json={"content_md": md},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["matched"] == 1
    assert "未匹配的附录" in body["unmatched"]
    chapter = client.get(
        f"/api/v1/projects/{project_id}/chapters/{body['chapter_ids'][0]}",
        headers=headers,
    ).json()["data"]
    assert chapter["locked_from_proposal"] is True
    assert "锁定原文" in chapter["content_md"]


def test_chapter_qc_empty(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    qc = client.post(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}/qc",
        headers=headers,
    )
    assert qc.status_code == 200
    rules = {f["rule_id"] for f in qc.json()["data"]["findings"]}
    assert "empty_content" in rules


def test_addendum_kind_accepted(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "补遗项目", "biz_type": "道路工程"},
    )
    assert created.status_code == 200
    pid = created.json()["data"]["id"]
    files = {"file": ("addendum.md", "# 补遗\n工期改为 18 个月。\n".encode("utf-8"), "text/markdown")}
    resp = client.post(
        f"/api/v1/projects/{pid}/sources",
        headers=headers,
        data={"kind": "addendum"},
        files=files,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["kind"] == "addendum"
