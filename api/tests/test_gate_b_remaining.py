"""Gate B 剩余：目录临时稿、回退事务、cancelled。"""
from __future__ import annotations

from app.domains.jobs.fencing import ExecutionClaim

import json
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
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.models import Job
from app.domains.outline.handlers import handle_gen_outline
from app.domains.outline.models import OutlineNode
from app.domains.plan.models import WritingPlan
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project, ProjectRevisionSnapshot, ProjectStepEvent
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


def _token(client: TestClient, username: str = "worker_gate_b2") -> str:
    password = "Passw0rd1"
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, UserRole.WORKER.value, password=password)
    finally:
        session.close()
    return login_token(client, username, password)


def _seed_project_at_write(session: Session, user_id: str) -> str:
    pid = str(uuid4())
    session.add(
        Project(
            id=pid,
            user_id=user_id,
            title="回退测试",
            biz_type="其他",
            current_step=ProjectStep.WRITE.value,
        )
    )
    session.add(
        WritingPlan(
            project_id=pid,
            content_md="正式规划正文",
            confirmed=True,
            revision=2,
        )
    )
    n1 = str(uuid4())
    n2 = str(uuid4())
    session.add_all(
        [
            OutlineNode(
                id=n1,
                project_id=pid,
                parent_id=None,
                title="第一章",
                level=1,
                target_words=100,
                sort=0,
            ),
            OutlineNode(
                id=n2,
                project_id=pid,
                parent_id=n1,
                title="1.1 小节",
                level=2,
                target_words=80,
                sort=1,
            ),
        ]
    )
    session.add(
        Chapter(
            id=str(uuid4()),
            project_id=pid,
            outline_node_id=n2,
            content_md="已有正文",
            status=ChapterStatus.DRAFT.value,
            version=3,
        )
    )
    session.commit()
    return pid


def test_rollback_write_to_outline_clears_chapters(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client)}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        from app.domains.auth.models import User

        user = session.query(User).filter(User.username == "worker_gate_b2").one()
        pid = _seed_project_at_write(session, user.id)
    finally:
        session.close()

    resp = client.post(
        f"/api/v1/projects/{pid}/rollback",
        headers=headers,
        json={"to": "outline"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["to_step"] == "outline"
    assert body["cleared_chapters"] >= 1
    assert body["cleared_outline"] is False
    assert body["cleared_plan"] is False

    session = factory()
    try:
        project = session.get(Project, pid)
        assert project is not None
        assert project.current_step == "outline"
        chapters = list(session.scalars(select(Chapter).where(Chapter.project_id == pid)))
        assert chapters
        assert all((c.content_md or "") == "" for c in chapters)
        assert all(c.status == ChapterStatus.EMPTY.value for c in chapters)
        nodes = list(session.scalars(select(OutlineNode).where(OutlineNode.project_id == pid)))
        assert len(nodes) == 2
        plan = session.get(WritingPlan, pid)
        assert plan is not None
        assert plan.content_md == "正式规划正文"
        events = list(
            session.scalars(select(ProjectStepEvent).where(ProjectStepEvent.project_id == pid))
        )
        assert len(events) == 1
        assert events[0].reason == "rollback"
    finally:
        session.close()


def test_rollback_outline_to_plan_clears_tree(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_token(client, 'worker_gate_b2b')}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        from app.domains.auth.models import User

        user = session.query(User).filter(User.username == "worker_gate_b2b").one()
        pid = _seed_project_at_write(session, user.id)
    finally:
        session.close()

    resp = client.post(
        f"/api/v1/projects/{pid}/rollback",
        headers=headers,
        json={"to": "plan"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["cleared_outline"] is True
    assert body["cleared_plan"] is False
    assert body.get("snapshot_id")

    session = factory()
    try:
        project = session.get(Project, pid)
        assert project is not None
        assert project.current_step == "plan"
        assert list(session.scalars(select(OutlineNode).where(OutlineNode.project_id == pid))) == []
        assert list(session.scalars(select(Chapter).where(Chapter.project_id == pid))) == []
        plan = session.get(WritingPlan, pid)
        assert plan is not None
        assert "正式规划" in plan.content_md
        snaps = list(
            session.scalars(
                select(ProjectRevisionSnapshot).where(ProjectRevisionSnapshot.project_id == pid)
            )
        )
        assert len(snaps) == 1
        payload = json.loads(snaps[0].payload_json)
        assert any(n.get("title") for n in payload["outline_nodes"])
        assert any((c.get("content_md") or "").strip() for c in payload["chapters"])
    finally:
        session.close()


def test_outline_stream_does_not_mutate_formal_tree(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = {"Authorization": f"Bearer {_token(client, 'worker_outline_prov')}"}
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session: Session = factory()
    try:
        from app.domains.auth.models import User

        user = session.query(User).filter(User.username == "worker_outline_prov").one()
        pid = str(uuid4())
        keep_id = str(uuid4())
        session.add(
            Project(
                id=pid,
                user_id=user.id,
                title="目录临时稿",
                biz_type="其他",
                current_step=ProjectStep.OUTLINE.value,
            )
        )
        session.add(
            WritingPlan(project_id=pid, content_md="规划", confirmed=True, revision=1)
        )
        session.add(
            OutlineNode(
                id=keep_id,
                project_id=pid,
                parent_id=None,
                title="保留章",
                level=1,
                target_words=10,
                sort=0,
            )
        )
        job = Job(
            id=str(uuid4()),
            type=JobType.GEN_OUTLINE.value,
            project_id=pid,
            user_id=user.id,
            payload_json="{}",
            status=JobStatus.RUNNING.value,
            attempts=1,
            lease_owner="t",
            claim_generation=1,
        )
        session.add(job)
        session.commit()
        job_id = job.id
        mid_seen: list[int] = []

        def fake_stream(**kwargs: object) -> LlmResult:
            on_delta = kwargs.get("on_delta")
            mid = json.dumps(
                {
                    "nodes": [
                        {
                            "node_key": "a",
                            "parent_key": None,
                            "title": "新章A",
                            "level": 1,
                            "score_refs": [],
                        }
                    ]
                },
                ensure_ascii=False,
            )
            if callable(on_delta):
                on_delta(mid)
                peek = factory()
                try:
                    mid_seen.append(
                        len(
                            list(
                                peek.scalars(
                                    select(OutlineNode).where(OutlineNode.project_id == pid)
                                )
                            )
                        )
                    )
                finally:
                    peek.close()
            # 默认 chapter_count=8 → node_count_budget=(64,176)；凑足下限以免被整树门禁挡下
            nodes = [
                {
                    "node_key": "a",
                    "parent_key": None,
                    "title": "新章A",
                    "level": 1,
                    "score_refs": [],
                },
                {
                    "node_key": "b",
                    "parent_key": None,
                    "title": "新章B",
                    "level": 1,
                    "score_refs": [],
                },
            ]
            for i in range(3, 65):
                nodes.append(
                    {
                        "node_key": f"n{i}",
                        "parent_key": "a",
                        "title": f"子节{i}",
                        "level": 2,
                        "score_refs": [],
                    }
                )
            final = json.dumps({"nodes": nodes}, ensure_ascii=False)
            if callable(on_delta):
                on_delta(final)
            return LlmResult(
                content=final,
                usage=LlmUsage(prompt_tokens=1, completion_tokens=2, total_tokens=3),
            )

        monkeypatch.setattr(openai_compat, "chat_stream", fake_stream)
        monkeypatch.setattr(
            "app.domains.outline.handlers.resolve_llm_for_user",
            lambda *a, **k: ResolvedLlm(
                model_ref="p:m",
                model_id="deepseek-v4-flash",
                base_url="https://x",
                api_key="sk",
                protocol="openai",
            ),
        )
        monkeypatch.setattr(
            "app.domains.outline.handlers.require_publish",
            lambda *a, **k: None,
        )
        monkeypatch.setattr(
            "app.domains.outline.handlers.load_catalog_basis",
            lambda *a, **k: ("score", []),
        )
        monkeypatch.setattr(
            "app.domains.outline.handlers.build_parse_context",
            lambda *a, **k: "",
        )

        handle_gen_outline(session, job, ExecutionClaim.from_job(job))
        session.commit()

        nodes = list(session.scalars(select(OutlineNode).where(OutlineNode.project_id == pid)))
        titles = {n.title for n in nodes}
        assert mid_seen and mid_seen[0] == 1  # 流式中仍只有「保留章」
        assert "新章A" in titles and "新章B" in titles
        assert "保留章" not in titles  # 成功后整树替换
    finally:
        session.close()
