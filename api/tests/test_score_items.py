"""评分项归一化与上下文拼装（不依赖真实 LLM）。"""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.parse.score_items import (
    format_scores_for_prompt,
    has_usable_scores,
    normalize_score_items,
)
from app.domains.plan.context import build_parse_context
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


def test_normalize_text_blob_not_dropped() -> None:
    items = normalize_score_items([{"text": "第12项 冬季施工措施（4分）\n细则若干"}])
    assert len(items) == 1
    assert "冬季" in items[0]["name"] or "第12项" in items[0]["name"]
    assert items[0]["detail"]
    assert items[0]["points"] == 4
    assert has_usable_scores(items)
    block = format_scores_for_prompt(items, with_ids=True)
    assert items[0]["id"] in block
    assert "冬季" in block or "第12项" in block
    assert "4" in block


def test_patch_text_blob_enters_parse_context(client: TestClient) -> None:
    password = "Passw0rd1"
    username = "worker_score"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    headers = {"Authorization": f"Bearer {login_token(client, username, password)}"}

    created = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "评分链路", "biz_type": "工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]

    patched = client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "养护", "summary": "一年期"},
            # 旧前端形态：整段 text blob
            "scores": [{"text": "质量保证措施（6分）\n方案完整得 6 分"}],
        },
    )
    assert patched.status_code == 200
    scores = patched.json()["data"]["scores"]
    assert isinstance(scores, list) and scores
    assert scores[0]["name"]
    assert scores[0]["id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    db: Session = SessionLocal()
    try:
        ctx = build_parse_context(db, project_id, md_limit=100)
    finally:
        db.close()
    assert "评分要点" in ctx
    assert "质量保证" in ctx or "6" in ctx
