"""流式协作取消：should_abort 中断目录 LLM 并标 cancelled。"""

from __future__ import annotations

import json
from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.auth.enums import UserRole
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.outline import handlers as outline_handlers
from app.domains.outline.handlers import OutlineJobError, handle_gen_outline
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.integrations.llm.base import LlmCancelled, LlmResult, LlmUsage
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


def test_gen_outline_aborts_when_stream_cancelled(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = create_user(db_session, "cancel_stream_w", UserRole.WORKER.value)
    pid = str(uuid4())
    db_session.add(
        Project(
            id=pid,
            user_id=user.id,
            title="取消流测",
            biz_type="道路工程",
            current_step="outline",
        )
    )
    db_session.add(
        WritingPlan(
            project_id=pid,
            content_md="规划",
            meta_json=json.dumps({"catalog_chapters": ["第一章"]}),
            confirmed=True,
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
        claim_generation=1,
        lease_owner="w1",
        cancel_requested=True,
    )
    db_session.add(job)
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
                "api_key": "sk",
                "protocol": "openai",
            },
        )(),
    )

    def boom_stream(**_kwargs):
        # 模拟 should_abort 命中
        raise LlmCancelled()

    monkeypatch.setattr(outline_handlers.tree, "chat_structured_stream", boom_stream)
    monkeypatch.setattr(outline_handlers.tree_support, "chat_structured_stream", boom_stream)
    monkeypatch.setattr(
        outline_handlers.tree,
        "build_outline_prompt_inputs",
        lambda *_a, **_k: type(
            "I",
            (),
            {
                "catalog_basis": "第一章",
                "directions": "",
                "plan_excerpt": "",
                "score_catalog": "",
                "hard_facts": "",
                "basis_mode": "score",
                "catalog_lines": ["第一章"],
                "chapter_count": 1,
                "score_allowlist": set(),
                "biz": type(
                    "B",
                    (),
                    {"biz_type": "道路工程", "biz_subtype": "", "biz_detail": ""},
                )(),
                "context_truncated": False,
            },
        )(),
    )

    with pytest.raises(OutlineJobError, match="用户取消") as ei:
        handle_gen_outline(db_session, job, ExecutionClaim.from_job(job), publish=False)
    assert ei.value.retryable is True
