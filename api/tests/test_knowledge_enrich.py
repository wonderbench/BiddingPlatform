"""M13b：知识库关键词摘要 Job（mock LLM，无外网）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.admin.models import UsageLog
from app.domains.jobs.enums import JobType
from app.domains.jobs.models import Job
from app.domains.knowledge import fts
from app.domains.knowledge.handlers import handle_enrich_knowledge
from app.domains.knowledge.models import KnowledgeItem
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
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


def test_enrich_knowledge_writes_keywords_and_usage(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = "password1"
    username = "worker_enrich"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    token = login_token(client, username, password)
    headers = {"Authorization": f"Bearer {token}"}

    content = "# 质量保证\n\n养护工程质量验收与过程控制措施。".encode("utf-8")
    uploaded = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={"file": ("质量保证.md", content, "text/markdown")},
    )
    assert uploaded.status_code == 200
    item_id = uploaded.json()["data"]["id"]

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    db: Session = SessionLocal()
    try:
        job = db.scalars(
            select(Job).where(
                Job.type == JobType.ENRICH_KNOWLEDGE.value,
                Job.payload_json.contains(item_id),
            )
        ).one()

        monkeypatch.setattr(
            "app.domains.knowledge.handlers.resolve_llm_for_user",
            lambda *args, **kwargs: ResolvedLlm(
                model_ref="p:m",
                model_id="deepseek-v4-flash",
                base_url="https://api.deepseek.com",
                api_key="sk-test",
                protocol="openai",
            ),
        )

        def fake_chat(**kwargs: object) -> LlmResult:
            return LlmResult(
                content='{"keywords": ["质量保证", "验收", "过程控制"], "summary": "养护质量保证与验收措施摘要。"}',
                usage=LlmUsage(prompt_tokens=3, completion_tokens=5, total_tokens=8),
            )

        monkeypatch.setattr(openai_compat, "chat", fake_chat)

        result = handle_enrich_knowledge(db, job, ExecutionClaim.from_job(job))
        assert result.get("keywords")
        assert "质量保证" in (result.get("keywords") or "")

        item = db.get(KnowledgeItem, item_id)
        assert item is not None
        assert item.keywords and "质量保证" in item.keywords
        assert item.summary and "养护" in item.summary
        assert item.enrich_status == "ready"

        usage = db.scalars(
            select(UsageLog).where(UsageLog.operation == "enrich_knowledge")
        ).all()
        assert any(u.status == "succeeded" for u in usage)
    finally:
        db.close()
