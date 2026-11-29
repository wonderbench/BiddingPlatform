"""目录树分批并行：仅 HTTP 并行，校验合并仍在主线程（零实调）。"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.outline import handlers as outline_handlers
from app.domains.outline.handlers import handle_gen_outline
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.integrations.llm.base import LlmResult, LlmUsage
from app.models import Base
from tests.auth_helpers import create_user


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


def _seed_outline_job(session: Session, *, titles: list[str]) -> tuple[Job, list[dict]]:
    user = create_user(session, "outline_par_w", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=user.id,
        title="并行目录测",
        biz_type="道路工程",
        current_step="outline",
    )
    session.add(project)
    session.add(
        WritingPlan(
            project_id=project.id,
            content_md="按章生成目录。",
            meta_json=json.dumps({"catalog_chapters": titles}, ensure_ascii=False),
            confirmed=True,
        )
    )
    drafts: list[dict] = []
    for i, title in enumerate(titles):
        drafts.append(
            {
                "id": str(uuid4()),
                "sort": i,
                "title": title,
                "content_md": f"{title} 编写方向要点。",
                "chapter_key": f"ck-{i + 1}",
            }
        )
    job = Job(
        id=str(uuid4()),
        type=JobType.GEN_OUTLINE.value,
        project_id=project.id,
        user_id=user.id,
        payload_json="{}",
        status=JobStatus.RUNNING.value,
        attempts=1,
        claim_generation=1,
        lease_owner="test-worker",
    )
    session.add(job)
    session.commit()
    return job, drafts


def test_outline_tree_batches_invoke_in_parallel(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    titles = ["第一章 组织保障", "第二章 质量保证"]
    job, drafts = _seed_outline_job(db_session, titles=titles)
    title_to_key = {d["title"]: d["chapter_key"] for d in drafts}

    monkeypatch.setattr(
        outline_handlers.tree,
        "resolve_llm_for_user",
        lambda *_a, **_k: type(
            "R",
            (),
            {
                "model_ref": "p:m",
                "model_id": "deepseek-v4-flash",
                "base_url": "https://example.invalid",
                "api_key": "sk-test",
            },
        )(),
    )

    lock = threading.Lock()
    active = 0
    peak = 0
    calls = 0

    def fake_invoke(*, rendered, resolved, should_abort=None) -> LlmResult:  # noqa: ARG001
        nonlocal active, peak, calls
        with lock:
            active += 1
            peak = max(peak, active)
            calls += 1
        time.sleep(0.2)
        blob = "\n".join(getattr(m, "content", "") or "" for m in rendered.messages)
        m = re.search(r"仅本章一级「([^」]+)」", blob)
        title = (m.group(1) if m else "").strip() or titles[0]
        ck = title_to_key[title]
        body = json.dumps(
            {
                "nodes": [
                    {
                        "node_key": "n1",
                        "parent_key": None,
                        "title": title,
                        "level": 1,
                        "chapter_key": ck,
                        "score_refs": [],
                    },
                    {
                        "node_key": "n2",
                        "parent_key": "n1",
                        "title": f"{title}-节1",
                        "level": 2,
                        "score_refs": [],
                    },
                ]
            },
            ensure_ascii=False,
        )
        with lock:
            active -= 1
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    monkeypatch.setattr(outline_handlers.tree, "_invoke_outline_batch_llm", fake_invoke)
    for _mod in (outline_handlers.tree, outline_handlers.tree_support):
        monkeypatch.setattr(
            _mod,
            "chat_structured_stream",
            lambda **_k: (_ for _ in ()).throw(AssertionError("并行路径不应走串行 chat")),
        )

    result = handle_gen_outline(
        db_session,
        job,
        ExecutionClaim.from_job(job),
        publish=False,
        draft_directions=drafts,
    )

    assert calls == 2
    assert peak >= 2
    # 两章各睡 0.2s：并行应明显短于串行 ~0.4s
    # 并发由 peak>=2 证明；不再断言墙钟耗时（CI/本机负载下阈值会偶发失败）
    assert result["node_count"] >= 4
    draft_nodes = result.get("draft_nodes") or []
    l1 = [n for n in draft_nodes if int(n.get("level") or 0) == 1]
    assert [n["title"] for n in l1] == titles
    get_settings.cache_clear()


def test_outline_tree_single_pending_stays_serial(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """仅一章待生成时即使 parallelism>1 也走串行 chat。"""
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    titles = ["第一章 组织保障", "第二章 质量保证"]
    job, drafts = _seed_outline_job(db_session, titles=titles)
    # 预置第一章草稿，resume 后仅剩一章
    job.result_json = json.dumps(
        {
            "draft_nodes": [
                {
                    "id": "a",
                    "node_key": "a",
                    "title": titles[0],
                    "level": 1,
                    "parent_id": None,
                    "chapter_key": drafts[0]["chapter_key"],
                    "score_refs": [],
                },
                {
                    "id": "a1",
                    "node_key": "a1",
                    "title": "1.1",
                    "level": 2,
                    "parent_id": "a",
                    "parent_key": "a",
                    "score_refs": [],
                },
            ]
        },
        ensure_ascii=False,
    )
    db_session.commit()

    monkeypatch.setattr(
        outline_handlers.tree,
        "resolve_llm_for_user",
        lambda *_a, **_k: type(
            "R",
            (),
            {
                "model_ref": "p:m",
                "model_id": "deepseek-v4-flash",
                "base_url": "https://example.invalid",
                "api_key": "sk-test",
            },
        )(),
    )

    invoke_calls = {"n": 0}
    chat_calls = {"n": 0}

    def fake_invoke(**_k) -> LlmResult:
        invoke_calls["n"] += 1
        return LlmResult(
            content="{}",
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    def fake_chat(**_kwargs) -> LlmResult:
        chat_calls["n"] += 1
        title = titles[1]
        ck = drafts[1]["chapter_key"]
        body = json.dumps(
            {
                "nodes": [
                    {
                        "node_key": "n1",
                        "parent_key": None,
                        "title": title,
                        "level": 1,
                        "chapter_key": ck,
                        "score_refs": [],
                    },
                    {
                        "node_key": "n2",
                        "parent_key": "n1",
                        "title": "2.1",
                        "level": 2,
                        "score_refs": [],
                    },
                ]
            },
            ensure_ascii=False,
        )
        return LlmResult(
            content=body,
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    monkeypatch.setattr(outline_handlers.tree, "_invoke_outline_batch_llm", fake_invoke)
    monkeypatch.setattr(outline_handlers.tree, "chat_structured_stream", fake_chat)
    monkeypatch.setattr(outline_handlers.tree_support, "chat_structured_stream", fake_chat)

    result = handle_gen_outline(
        db_session,
        job,
        ExecutionClaim.from_job(job),
        publish=False,
        draft_directions=drafts,
    )
    assert chat_calls["n"] == 1
    assert invoke_calls["n"] == 0
    assert result["node_count"] >= 4
    get_settings.cache_clear()
