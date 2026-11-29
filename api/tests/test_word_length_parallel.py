"""篇幅批间并行：仅 HTTP 并行（零实调）。"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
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
from app.domains.outline import word_length_llm as wl_mod
from app.domains.outline.models import OutlineNode
from app.domains.outline.word_length_llm import assign_gears_via_llm
from app.domains.projects.models import Project
from app.integrations.llm.base import LlmResult, LlmUsage
from app.models import Base
from tests.auth_helpers import create_user


@pytest.fixture()
def db_session():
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


def _seed(session: Session, *, leaf_count: int) -> tuple[Job, list[OutlineNode]]:
    user = create_user(session, "wl_par_worker", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=user.id,
        title="篇幅并行",
        biz_type="道路工程",
        current_step="outline",
    )
    session.add(project)
    leaves: list[OutlineNode] = []
    for i in range(leaf_count):
        n = OutlineNode(
            id=str(uuid4()),
            project_id=project.id,
            parent_id=None,
            title=f"叶{i}",
            sort=i,
            level=1,
        )
        session.add(n)
        leaves.append(n)
    job = Job(
        id=str(uuid4()),
        type=JobType.ALLOC_WORD_LENGTH.value,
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
    return job, leaves


def test_word_length_batches_invoke_in_parallel(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    job, leaves = _seed(db_session, leaf_count=15)  # 2 批 × 10

    monkeypatch.setattr(
        wl_mod,
        "SettingsAiRepository",
        lambda _db: SimpleNamespace(
            get_defaults=lambda _uid: SimpleNamespace(
                write_model_ref="p:m", plan_model_ref=None
            )
        ),
    )
    monkeypatch.setattr(
        wl_mod,
        "resolve_llm_for_user",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
    )
    monkeypatch.setattr(wl_mod, "load_project_biz", lambda *_a, **_k: SimpleNamespace(biz_type="道路"))
    monkeypatch.setattr(wl_mod, "_score_catalog", lambda *_a, **_k: [])
    monkeypatch.setattr(
        wl_mod,
        "OutlineRepository",
        lambda _db: SimpleNamespace(list_flat=lambda _pid: leaves),
    )

    lock = threading.Lock()
    active = 0
    peak = 0
    calls = 0

    def fake_invoke(*, rendered, resolved):  # noqa: ARG001
        nonlocal active, peak, calls
        with lock:
            active += 1
            peak = max(peak, active)
            calls += 1
        time.sleep(0.2)
        with lock:
            active -= 1
        return LlmResult(
            content='{"items":[{"node_id":"__none__","gear":600,"basis":"parallel-test"}]}',
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    monkeypatch.setattr(wl_mod, "_invoke_word_length_llm", fake_invoke)
    monkeypatch.setattr(wl_mod, "record_usage", lambda *_a, **_k: None)

    result = assign_gears_via_llm(
        db_session,
        job,
        claim=ExecutionClaim.from_job(job),
        project_id=job.project_id or "",
        user_id=job.user_id or "",
        leaves=leaves,
        score_points={},
        load_refs=lambda _j: [],
    )

    assert calls == 2
    assert peak >= 2
    # 并发由 peak>=2 证明；不再断言墙钟耗时（CI/本机负载下阈值会偶发失败）
    assert result == {}
    get_settings.cache_clear()
