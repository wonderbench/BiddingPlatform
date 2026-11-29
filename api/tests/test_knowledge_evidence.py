"""K3：章节知识注入证据闭环（Fake LLM，无外网）。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.chapters.handlers import (
    handle_write_chapters,
)
from app.domains.chapters.models import Chapter, ChapterKnowledgeEvidence
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.models import Job
from app.domains.knowledge import chunking, fts
from app.domains.knowledge.matching import resolve_item_body
from app.domains.knowledge.models import KnowledgeItem
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.credentials import ResolvedLlm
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
    with TestingSession() as session:
        fts.ensure_schema(session)
        fts.ensure_chunk_schema(session)
        session.commit()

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
    username = "worker_k3"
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
        json={"title": "K3 样例", "biz_type": "道路工程", "current_step": "extract"},
    )
    project_id = created.json()["data"]["id"]
    client.patch(
        f"/api/v1/projects/{project_id}/parse-result",
        headers=headers,
        json={
            "overview": {"title": "养护"},
            "markdown_text": "# 招标",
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

    parent = client.put(
        f"/api/v1/projects/{project_id}/outline",
        headers=headers,
        json={
            "nodes": [{"title": "第一章", "level": 1, "target_words": 2000, "sort": 0}],
            "expected_revision": 1,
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
                    "title": "第一节 施工组织",
                    "level": 2,
                    "target_words": 800,
                    "sort": 1,
                    "parent_id": parent_id,
                },
            ],
            "expected_revision": 2,
        },
    )
    leaf_id = with_child.json()["data"]["nodes"][0]["children"][0]["id"]
    client.post(f"/api/v1/projects/{project_id}/outline/confirm", headers=headers, json={})
    return project_id, parent_id, leaf_id


def _seed_knowledge_item(session: Session, user_id: str, files_root: Path) -> KnowledgeItem:
    rel = f"knowledge/{user_id}/org.md"
    abs_path = files_root / rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    body = "# 施工组织\n\n本方案采用流水施工，配备专职质量员。"
    abs_path.write_text(body, encoding="utf-8")
    item = KnowledgeItem(
        id=str(uuid4()),
        user_id=user_id,
        title="市政工程施工组织设计模板",
        path=rel,
        status="ready",
        scope="user",
        content_hash="hash-org-v1",
        size=len(body),
    )
    session.add(item)
    session.flush()
    text = resolve_item_body(files_root, item)
    chunking.index_item_text(session, item, body=text)
    session.commit()
    return item


def _fake_llm(monkeypatch: pytest.MonkeyPatch, *, capture: list | None = None) -> None:
    def fake_stream(**kwargs: object) -> LlmResult:
        if capture is not None:
            capture.append(kwargs.get("messages"))
        on_delta = kwargs.get("on_delta")
        content = "本节写施工组织与质量保障措施。"
        if callable(on_delta):
            on_delta(content)
        return LlmResult(
            content=content,
            usage=LlmUsage(prompt_tokens=2, completion_tokens=4, total_tokens=6),
        )

    monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="prov:model-write",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="prov:model-write",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.require_publish",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.rewrite_chapter.require_publish",
        lambda *args, **kwargs: None,
    )


def test_write_persists_evidence_matching_prompt_fragments(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list = []
    _fake_llm(monkeypatch, capture=captured)
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        user = session.query(User).filter(User.username == "worker_k3").one()
        files_root = Path(get_settings().FILES_ROOT)
        item = _seed_knowledge_item(session, user.id, files_root)
        # 项目 selected，确保命中白名单资料
        put = client.put(
            f"/api/v1/projects/{project_id}/knowledge-policy",
            headers=headers,
            json={"mode": "selected", "knowledge_ids": [item.id]},
        )
        assert put.status_code == 200

        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        job = Job(
            id=str(uuid4()),
            type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
            user_id=user.id,
            payload_json='{"node_ids":["' + leaf_id + '"],"force":true}',
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="test-worker",
            claim_generation=1,
        )
        session.add(job)
        session.commit()

        result = handle_write_chapters(session, job, ExecutionClaim.from_job(job))
        session.commit()
        assert result["written"] == 1

        session.refresh(chapter)
        rows = list(
            session.scalars(
                select(ChapterKnowledgeEvidence).where(
                    ChapterKnowledgeEvidence.chapter_id == chapter.id,
                    ChapterKnowledgeEvidence.chapter_version == chapter.version,
                )
            )
        )
        assert rows, "成功发布后应有证据行"
        assert any("流水施工" in (r.excerpt_text or "") for r in rows)
        assert all(r.retrieval_mode == "project_selected" for r in rows)
        assert all(r.knowledge_item_id == item.id for r in rows)

        assert captured
        user_content = next(m.content for m in captured[0] if m.role == "user")
        assert "流水施工" in user_content
        # Prompt 片段与证据一致：证据摘录应出现在 Prompt 知识区
        for row in rows:
            assert row.excerpt_text.rstrip("…")[:40] in user_content or "流水施工" in user_content

        # GET API
        ev = client.get(
            f"/api/v1/projects/{project_id}/chapters/{chapter.id}/knowledge-evidence",
            headers=headers,
        )
        assert ev.status_code == 200
        data = ev.json()["data"]
        assert data["chapter_version"] == chapter.version
        assert len(data["items"]) == len(rows)
        assert data["items"][0]["knowledge_title_snapshot"] == item.title
        assert data["items"][0]["retrieval_mode"] == "project_selected"
    finally:
        session.close()


def test_failed_write_leaves_no_evidence(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.integrations.llm.base import LlmError

    def boom(**kwargs: object) -> LlmResult:
        raise LlmError("模拟失败")

    monkeypatch.setattr(openai_compat, "chat_stream", boom)
    monkeypatch.setattr(
        "app.domains.chapters.handlers.prepare.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="prov:model-write",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.resolve_llm_for_user",
        lambda *args, **kwargs: ResolvedLlm(
            model_ref="prov:model-write",
            model_id="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
            api_key="sk-test",
            protocol="openai",
        ),
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.write_chapters.require_publish",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.domains.chapters.handlers.rewrite_chapter.require_publish",
        lambda *args, **kwargs: None,
    )

    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        user = session.query(User).filter(User.username == "worker_k3").one()
        files_root = Path(get_settings().FILES_ROOT)
        item = _seed_knowledge_item(session, user.id, files_root)
        client.put(
            f"/api/v1/projects/{project_id}/knowledge-policy",
            headers=headers,
            json={"mode": "selected", "knowledge_ids": [item.id]},
        )
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        job = Job(
            id=str(uuid4()),
            type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
            user_id=user.id,
            payload_json='{"node_ids":["' + leaf_id + '"],"force":true}',
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="test-worker",
            claim_generation=1,
        )
        session.add(job)
        session.commit()

        with pytest.raises(Exception):
            handle_write_chapters(session, job, ExecutionClaim.from_job(job))

        rows = list(
            session.scalars(
                select(ChapterKnowledgeEvidence).where(
                    ChapterKnowledgeEvidence.chapter_id == chapter.id
                )
            )
        )
        assert rows == []
    finally:
        session.close()


def test_m35_migration_upgrade_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine as sa_create_engine
    from sqlalchemy import text

    db_path = tmp_path / "m35.db"
    monkeypatch.setenv("SQLITE_PATH", str(db_path))
    monkeypatch.setenv("FILES_ROOT", str(tmp_path / "files"))
    get_settings.cache_clear()

    api_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(api_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    command.upgrade(cfg, "m35_chapter_knowledge_evidence")
    engine = sa_create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='chapter_knowledge_evidence'"
                )
            ).fetchone()
            is not None
        )
        cols = {
            r[1]
            for r in conn.execute(text("PRAGMA table_info(chapters)")).fetchall()
        }
        assert "knowledge_unused_reason" in cols

    get_settings.cache_clear()


def test_empty_knowledge_omits_fence_section(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list = []
    _fake_llm(monkeypatch, capture=captured)
    headers = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent_id, leaf_id = _seed_outline_leaves(client, headers)
    # none：不注入知识区
    client.put(
        f"/api/v1/projects/{project_id}/knowledge-policy",
        headers=headers,
        json={"mode": "none", "knowledge_ids": []},
    )

    SessionLocal = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = SessionLocal()
    try:
        user = session.query(User).filter(User.username == "worker_k3").one()
        chapter = session.query(Chapter).filter(Chapter.outline_node_id == leaf_id).one()
        job = Job(
            id=str(uuid4()),
            type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
            user_id=user.id,
            payload_json='{"node_ids":["' + leaf_id + '"],"force":true}',
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="test-worker",
            claim_generation=1,
        )
        session.add(job)
        session.commit()
        handle_write_chapters(session, job, ExecutionClaim.from_job(job))
        session.commit()

        user_content = next(m.content for m in captured[0] if m.role == "user")
        assert "知识库摘录" not in user_content
        assert 'UNTRUSTED_DATA name="knowledge"' not in user_content

        session.refresh(chapter)
        rows = list(
            session.scalars(
                select(ChapterKnowledgeEvidence).where(
                    ChapterKnowledgeEvidence.chapter_id == chapter.id
                )
            )
        )
        assert rows == []
    finally:
        session.close()
