"""M13b：知识库 PDF 解析 ingest（MinerU mock，无外网）。"""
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
from app.core.crypto import encrypt_secret
from app.core.db import get_db
from app.domains.jobs.enums import JobType
from app.domains.jobs.models import Job
from app.domains.knowledge import fts
from app.domains.knowledge.handlers import handle_parse_knowledge
from app.domains.knowledge.models import KnowledgeItem
from app.domains.settings_ai.models import MINERU_SYSTEM_ID, MineruSettings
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


def test_upload_pdf_parse_ready_and_fts(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = "password1"
    username = "worker_parse_kb"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
        settings = get_settings()
        session.add(
            MineruSettings(
                id=MINERU_SYSTEM_ID,
                token_enc=encrypt_secret("tok-test", settings.credential_encryption_key),
                model_version="pipeline",
            )
        )
        session.commit()
    finally:
        session.close()

    token = login_token(client, username, password)
    headers = {"Authorization": f"Bearer {token}"}

    # 假 PDF 字节即可；解析被 mock
    uploaded = client.post(
        "/api/v1/knowledge",
        headers=headers,
        files={"file": ("施工组织.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert uploaded.status_code == 200
    item = uploaded.json()["data"]
    assert item["status"] == "processing"
    item_id = item["id"]

    monkeypatch.setattr(
        "app.domains.knowledge.handlers.parse_document_to_markdown",
        lambda **kwargs: "# 施工组织设计\n\n本方案采用流水施工组织措施。",
    )

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    db: Session = SessionLocal()
    try:
        job = db.scalars(
            select(Job).where(
                Job.type == JobType.PARSE_KNOWLEDGE.value,
                Job.payload_json.contains(item_id),
            )
        ).one()
        result = handle_parse_knowledge(db, job, ExecutionClaim.from_job(job))
        assert result["parsed_md_path"]

        row = db.get(KnowledgeItem, item_id)
        assert row is not None
        assert row.status == "ready"
        assert row.parsed_md_path

        hits = fts.search(db, "流水施工组织", limit=5)
        assert any(hid == item_id for hid, _ in hits)

        enrich = db.scalars(
            select(Job).where(Job.type == JobType.ENRICH_KNOWLEDGE.value)
        ).all()
        assert any(item_id in (j.payload_json or "") for j in enrich)
    finally:
        db.close()
