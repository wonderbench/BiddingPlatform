"""编写方向批间并行：仅 HTTP 并行，落库仍在主线程（零实调）。"""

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
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.outline import handlers as outline_handlers
from app.domains.outline.handlers import handle_gen_outline_directions
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.integrations.llm.base import LlmResult, LlmUsage
from app.models import Base
from tests.auth_helpers import create_user

_STRUCTURED = (
    "1. 项目概况与核心需求认知\n"
    "(1) 阐述对本标段养护范围的理解。\n"
    "(2) 分析合同期限与结算机制。\n"
    "2. 养护作业内容深度解析\n"
    "(1) 梳理路面坑洼填补工艺要点。\n"
    "(2) 明确井盖缺失补缺要求。\n"
    "3. 工程量清单关键工序响应\n"
    "(1) 针对道路工程分析铣刨工艺。\n"
    "(2) 针对排水工程阐述管线更换。\n"
    "4. 资源配置与硬性指标响应\n"
    "(1) 响应人员年龄与社保要求。\n"
    "(2) 落实巡视车辆配备。\n"
)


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


def _seed_job(session: Session, *, titles: list[str]) -> Job:
    user = create_user(session, "dir_par_worker", UserRole.WORKER.value)
    project = Project(
        id=str(uuid4()),
        user_id=user.id,
        title="并行方向测",
        biz_type="道路工程",
        current_step="outline",
    )
    session.add(project)
    session.add(WritingPlan(project_id=project.id, content_md="按章编写方向。"))
    job = Job(
        id=str(uuid4()),
        type=JobType.GEN_OUTLINE_DIRECTIONS.value,
        project_id=project.id,
        user_id=user.id,
        payload_json=json.dumps({"chapter_titles": titles}, ensure_ascii=False),
        status=JobStatus.RUNNING.value,
        attempts=1,
        claim_generation=1,
        lease_owner="test-worker",
    )
    session.add(job)
    session.commit()
    return job


def test_directions_batches_invoke_in_parallel(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    titles = [f"第{i}章 组织保障{i}" for i in range(1, 7)]  # 轻章 → 2 批 × 3
    job = _seed_job(db_session, titles=titles)

    monkeypatch.setattr(
        outline_handlers.directions,
        "_resolve_llm",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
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
        with lock:
            active -= 1
        return LlmResult(
            content="{}",
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    def fake_finalize(*, inputs, **_kwargs) -> list[dict]:
        return [
            {"chapter_key": ck, "title": title, "content": _STRUCTURED}
            for ck, title in inputs.expected
        ]

    monkeypatch.setattr(outline_handlers.directions, "_invoke_directions_llm", fake_invoke)
    monkeypatch.setattr(outline_handlers.directions_llm, "_invoke_directions_llm", fake_invoke)
    monkeypatch.setattr(outline_handlers.directions, "_finalize_directions_llm_result", fake_finalize)
    monkeypatch.setattr(outline_handlers.directions_llm, "_finalize_directions_llm_result", fake_finalize)
    # 并行路径不应走串行流式批
    for _mod in (outline_handlers.directions, outline_handlers.directions_llm):
        monkeypatch.setattr(
            _mod,
            "_llm_directions_batch",
            lambda **_k: (_ for _ in ()).throw(AssertionError("串行批路径不应触发")),
        )

    started = time.monotonic()
    result = handle_gen_outline_directions(
        db_session, job, ExecutionClaim.from_job(job), publish=True
    )
    elapsed = time.monotonic() - started

    assert calls == 2
    # 两批同时在途即证明并行；不再断言墙钟耗时（CI 机器慢时 0.35s 阈值会偶发失败）
    assert peak >= 2
    assert elapsed > 0
    assert result["count"] == 6
    assert result["structured_count"] == 6
    assert result.get("formal_published") is True
    get_settings.cache_clear()


def test_directions_single_batch_stays_serial(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_JOB_PARALLELISM", "2")
    get_settings.cache_clear()

    job = _seed_job(db_session, titles=["第一章 概况", "第二章 质量"])

    monkeypatch.setattr(
        outline_handlers.directions,
        "_resolve_llm",
        lambda *_a, **_k: SimpleNamespace(
            model_ref="p:m",
            model_id="deepseek-v4-flash",
            base_url="https://example.invalid",
            api_key="sk-test",
        ),
    )

    invoke_calls = {"n": 0}
    batch_calls = {"n": 0}

    def fake_invoke(**_k) -> LlmResult:
        invoke_calls["n"] += 1
        return LlmResult(
            content="{}",
            usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    def fake_batch(**_kwargs) -> list[dict]:
        batch_calls["n"] += 1
        chunk = _kwargs.get("chapters") or []
        return [
            {"chapter_key": ck, "title": title, "content": _STRUCTURED}
            for ck, title in chunk
        ]

    monkeypatch.setattr(outline_handlers.directions, "_invoke_directions_llm", fake_invoke)
    monkeypatch.setattr(outline_handlers.directions_llm, "_invoke_directions_llm", fake_invoke)
    monkeypatch.setattr(outline_handlers.directions, "_llm_directions_batch", fake_batch)
    monkeypatch.setattr(outline_handlers.directions_llm, "_llm_directions_batch", fake_batch)

    result = handle_gen_outline_directions(
        db_session, job, ExecutionClaim.from_job(job), publish=True
    )
    assert batch_calls["n"] == 1
    assert invoke_calls["n"] == 0
    assert result["count"] == 2
    get_settings.cache_clear()
