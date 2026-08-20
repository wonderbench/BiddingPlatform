"""M14 Slice C：写标 → 质检深链 create_from_writing。"""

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
from app.domains.audit.models import AuditProject
from app.domains.auth.enums import UserRole
from app.domains.parse.models import ParseResult
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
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

    # 不跑 extract Job，避免依赖 LLM；仍 mock 以防误触发
    def fake_chat(**_kwargs: object) -> LlmResult:
        return LlmResult(
            content="{}",
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    monkeypatch.setattr(openai_compat, "chat", fake_chat)
    monkeypatch.setattr(
        "app.domains.audit.handlers.resolve_llm_for_user",
        lambda *_a, **_k: ResolvedLlm(
            model_ref="test:1",
            model_id="deepseek-v4-flash",
            base_url="http://llm.test",
            api_key="sk-test",
            protocol="openai",
        ),
    )

    with TestClient(app) as test_client:
        test_client.sync_session_factory = TestingSession  # type: ignore[attr-defined]
        test_client.files_root = files_root  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _worker_headers(client: TestClient, username: str = "worker_from_writing") -> dict[str, str]:
    password = "Passw0rd1"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return {"Authorization": f"Bearer {login_token(client, username, password)}"}


def _seed_writing_ready(client: TestClient, headers: dict[str, str]) -> str:
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    listed = client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers)
    assert listed.status_code == 200
    chapter_id = listed.json()["data"]["chapters"][0]["id"]
    assert listed.json()["data"]["chapters"][0]["outline_node_id"] == leaf_id
    patched = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=headers,
        json={
            "content_md": "## 质量保障\n\n本章写明投标保证金与技术响应。",
            "expected_version": 1,
        },
    )
    assert patched.status_code == 200
    return project_id


def test_create_from_writing_ok(client: TestClient) -> None:
    headers = _worker_headers(client)
    project_id = _seed_writing_ready(client, headers)
    files_root: Path = client.files_root  # type: ignore[attr-defined]
    factory = client.sync_session_factory  # type: ignore[attr-defined]

    session = factory()
    try:
        parse_row = session.get(ParseResult, project_id)
        assert parse_row is not None
        assert parse_row.markdown_path
        md_rel = parse_row.markdown_path
        assert (files_root / md_rel).is_file()
    finally:
        session.close()

    resp = client.post(f"/api/v1/audit/projects/from-writing/{project_id}", headers=headers)
    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["source_project_id"] == project_id
    assert body["status"] == "parsing"
    assert body["extract_job_id"]
    assert "质检" in body["name"]

    session = factory()
    try:
        audit = session.get(AuditProject, body["id"])
        assert audit is not None
        assert audit.source_project_id == project_id
        assert audit.tender_text_path == md_rel
        assert audit.bid_path
        assert audit.bid_text_path == audit.bid_path
        assert (files_root / audit.bid_path).is_file()
        bid_text = (files_root / audit.bid_path).read_text(encoding="utf-8")
        assert "质量保障" in bid_text or "第一章" in bid_text
        assert "content" in (audit.check_types_json or "")
    finally:
        session.close()


def test_create_from_writing_viewer_forbidden(client: TestClient) -> None:
    worker_headers = _worker_headers(client, "worker_owner_a")
    project_id = _seed_writing_ready(client, worker_headers)

    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, "viewer_fw", UserRole.VIEWER.value, password="Passw0rd1")
    finally:
        session.close()
    viewer_headers = {
        "Authorization": f"Bearer {login_token(client, 'viewer_fw', 'Passw0rd1')}"
    }

    resp = client.post(
        f"/api/v1/audit/projects/from-writing/{project_id}",
        headers=viewer_headers,
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == 40313


def test_create_from_writing_other_worker_denied(client: TestClient) -> None:
    owner_headers = _worker_headers(client, "worker_owner_b")
    project_id = _seed_writing_ready(client, owner_headers)

    other_headers = _worker_headers(client, "worker_other_c")
    resp = client.post(
        f"/api/v1/audit/projects/from-writing/{project_id}",
        headers=other_headers,
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == 40401
