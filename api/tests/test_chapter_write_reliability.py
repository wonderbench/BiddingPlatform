"""写章可靠性：确定性错误终态、取消作用域、流完成性门禁（最小集）。"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.handlers import ChapterJobError
from app.domains.chapters.models import Chapter
from app.domains.chapters.validators import validate_chapter_markdown
from app.domains.jobs.cancel_finalize import finalize_cancelled_job
from app.domains.jobs.enums import JobType
from app.domains.jobs.models import Job
from app.integrations.llm.prompts.chapter import (
    CHAPTER_SINGLE_REQUEST_CHAR_CAP,
    assert_single_request_target,
)
from app.models import Base


def test_chapter_job_error_retryable_flag() -> None:
    assert ChapterJobError("x").retryable is True
    assert ChapterJobError("x", retryable=False).retryable is False


def test_assert_single_request_target_rejects_over_cap() -> None:
    assert_single_request_target(CHAPTER_SINGLE_REQUEST_CHAR_CAP)
    try:
        assert_single_request_target(CHAPTER_SINGLE_REQUEST_CHAR_CAP + 1)
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        err = ChapterJobError(str(exc), retryable=False)
        assert err.retryable is False
        assert str(CHAPTER_SINGLE_REQUEST_CHAR_CAP) in err.message


def test_incomplete_stream_finish_reason_is_fatal() -> None:
    result = validate_chapter_markdown(
        "### 小节\n措施与责任说明若干字。",
        title="测试章",
        target_words=300,
        finish_reason="incomplete_stream",
    )
    assert result.status == "failed"
    assert "finish_reason_length" in result.flags


def test_cancel_finalize_write_scopes_by_node_ids() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = Session()
    try:
        project_id = "proj-cancel-scope"
        session.add(
            Chapter(
                id="ch-a",
                project_id=project_id,
                outline_node_id="node-a",
                content_md="",
                status=ChapterStatus.GENERATING.value,
                version=1,
            )
        )
        session.add(
            Chapter(
                id="ch-b",
                project_id=project_id,
                outline_node_id="node-b",
                content_md="已有正文",
                status=ChapterStatus.GENERATING.value,
                version=1,
            )
        )
        job = Job(
            id="job-a",
            type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
            user_id="u1",
            payload_json='{"node_ids":["node-a"]}',
            status="running",
            attempts=1,
            cancel_requested=True,
        )
        session.add(job)
        session.commit()

        finalize_cancelled_job(session, job)
        session.commit()

        a = session.get(Chapter, "ch-a")
        b = session.get(Chapter, "ch-b")
        assert a is not None and a.status == ChapterStatus.EMPTY.value
        # 不在本 Job node_ids 内的 generating 不得误清
        assert b is not None and b.status == ChapterStatus.GENERATING.value
    finally:
        session.close()
