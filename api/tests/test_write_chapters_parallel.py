"""正文撰写批内并行：仅 HTTP 并行，落库仍在主线程（零实调）。"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.chapters import handlers as chapters_handlers
from app.domains.chapters.handlers import generate as h_generate
from app.domains.chapters.handlers import prepare as h_prepare
from app.domains.chapters.handlers import write_chapters as h_write
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.handlers import ChapterJobError, handle_write_chapters
from app.domains.chapters.models import Chapter
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.outline.models import OutlineNode
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.integrations.llm.base import LlmResult, LlmUsage
from app.models import Base
from tests.auth_helpers import create_user

_BODY = "本节写养护质量保障措施与过程检查，落实巡视与整改闭环。"


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


def _seed_write_job(session: Session, *, leaf_titles: list[str]) -> tuple[Job, list[str]]:
    user = create_user(session, "write_par_worker", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=user.id,
        title="并行撰写测",
        biz_type="道路工程",
        current_step="write",
    )
    session.add(project)
    session.add(WritingPlan(project_id=project.id, content_md="按叶撰写。"))
    parent_id = str(uuid4())
    session.add(
        OutlineNode(
            id=parent_id,
            project_id=project.id,
            parent_id=None,
            title="第一章 组织保障",
            level=1,
            target_words=0,
            sort=0,
            chapter_key="ch1",
        )
    )
    leaf_ids: list[str] = []
    for i, title in enumerate(leaf_titles):
        leaf_id = str(uuid4())
        leaf_ids.append(leaf_id)
        session.add(
            OutlineNode(
                id=leaf_id,
                project_id=project.id,
                parent_id=parent_id,
                title=title,
                level=2,
                target_words=0,
                sort=i + 1,
            )
        )
    job = Job(
        id=str(uuid4()),
        type=JobType.WRITE_CHAPTERS.value,
        project_id=project.id,
        user_id=user.id,
        payload_json=json.dumps({"node_ids": leaf_ids}, ensure_ascii=False),
        status=JobStatus.RUNNING.value,
        attempts=1,
        claim_generation=1,
        lease_owner="test-worker",
    )
    session.add(job)
    session.commit()
    return job, leaf_ids


def test_write_chapters_batch_invokes_in_parallel(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    job, _leaf_ids = _seed_write_job(
        db_session, leaf_titles=["第一节 质量", "第二节 安全"]
    )

    monkeypatch.setattr(
        h_prepare,
        "resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
    )
    monkeypatch.setattr(
        h_write,
        "resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
    )
    monkeypatch.setattr(h_write, "require_publish", lambda *_a, **_k: None)

    lock = threading.Lock()
    active = 0
    peak = 0
    calls = 0

    def fake_invoke(*, rendered, resolved, should_abort=None, on_delta=None) -> LlmResult:  # noqa: ARG001
        nonlocal active, peak, calls
        with lock:
            active += 1
            peak = max(peak, active)
            calls += 1
        time.sleep(0.2)
        with lock:
            active -= 1
        return LlmResult(
            content=_BODY,
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    monkeypatch.setattr(h_generate, "_invoke_chapter_llm", fake_invoke)
    monkeypatch.setattr(h_write, "_invoke_chapter_llm", fake_invoke)
    # 并行路径不应回退到串行编排（带流式 on_delta）
    monkeypatch.setattr(
        h_write,
        "_generate_chapter_content",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("串行路径不应触发")),
    )

    result = handle_write_chapters(db_session, job, ExecutionClaim.from_job(job))

    assert calls == 2
    assert peak >= 2
    assert result["written"] == 2
    assert result["llm_parallelism"] == 2
    assert result["write_batch_size"] == 2
    get_settings.cache_clear()


def test_write_chapters_cancel_keeps_completed_draft(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    job, leaf_ids = _seed_write_job(
        db_session, leaf_titles=["第一节 质量", "第二节 安全"]
    )

    monkeypatch.setattr(
        h_prepare,
        "resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
    )
    monkeypatch.setattr(
        h_write,
        "resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
    )
    monkeypatch.setattr(h_write, "require_publish", lambda *_a, **_k: None)

    def fake_invoke(*, rendered, resolved, should_abort=None, on_delta=None) -> LlmResult:  # noqa: ARG001
        time.sleep(0.05)
        return LlmResult(
            content=_BODY,
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    monkeypatch.setattr(h_generate, "_invoke_chapter_llm", fake_invoke)
    monkeypatch.setattr(h_write, "_invoke_chapter_llm", fake_invoke)

    finalize_n = {"n": 0}
    orig_finalize = chapters_handlers._finalize_chapter_generation

    def wrap_finalize(db, prepared, llm_out):
        out = orig_finalize(db, prepared, llm_out)
        finalize_n["n"] += 1
        # 首章 finalize 后置取消：下一轮 as_completed 在落库前拦截
        if finalize_n["n"] == 1:
            row = db.get(Job, job.id)
            assert row is not None
            row.cancel_requested = True
            db.commit()
        return out

    monkeypatch.setattr(h_generate, "_finalize_chapter_generation", wrap_finalize)
    monkeypatch.setattr(h_write, "_finalize_chapter_generation", wrap_finalize)

    with pytest.raises(ChapterJobError, match="用户取消"):
        handle_write_chapters(db_session, job, ExecutionClaim.from_job(job))

    chapters = {
        c.outline_node_id: c
        for c in db_session.query(Chapter).filter(Chapter.project_id == job.project_id).all()
    }
    statuses = {chapters[nid].status for nid in leaf_ids}
    drafts = [c for c in chapters.values() if c.status == ChapterStatus.DRAFT.value]
    generating = [c for c in chapters.values() if c.status == ChapterStatus.GENERATING.value]
    assert len(drafts) == 1
    assert (drafts[0].content_md or "").startswith("本节写养护")
    assert not generating
    # 另一章回退为空（非 generating）
    assert ChapterStatus.EMPTY.value in statuses
    get_settings.cache_clear()
