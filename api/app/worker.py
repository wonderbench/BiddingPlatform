"""Worker：认领 Job 租约并按类型分发。"""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Callable, Iterator

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session_factory, init_db_engine
from app.domains.jobs.enums import JobType
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.chapters.handlers import ChapterJobError, handle_rewrite_chapter, handle_write_chapters
from app.domains.outline.handlers import (
    OutlineJobError,
    handle_gen_outline,
    handle_gen_outline_chapter_preview,
    handle_gen_outline_direction_one,
    handle_gen_outline_directions,
)
from app.domains.outline.ai_edit import (
    handle_outline_ai_diff,
    handle_outline_ai_expand,
    handle_outline_ai_optimize,
)
from app.domains.parse.handlers import (
    ParseJobError,
    handle_extract_structure,
    handle_parse_markdown,
    handle_parse_mineru,
)
from app.domains.export.handlers import ExportJobError, handle_export_docx
from app.domains.plan.handlers import PlanJobError, handle_gen_plan
from app.domains.audit.handlers import AuditJobError, handle_audit_content_qc, handle_audit_extract_framework
from app.domains.knowledge.handlers import (
    KnowledgeJobError,
    handle_enrich_knowledge,
    handle_parse_knowledge,
)

# 确保模型注册
import app.domains.auth.models  # noqa: F401
import app.domains.jobs.models  # noqa: F401
import app.domains.parse.models  # noqa: F401
import app.domains.projects.models  # noqa: F401
import app.domains.settings_ai.models  # noqa: F401
import app.domains.outline.models  # noqa: F401
import app.domains.plan.models  # noqa: F401
import app.domains.chapters.models  # noqa: F401
import app.domains.export.models  # noqa: F401
import app.domains.sources.models  # noqa: F401
import app.domains.audit.models  # noqa: F401
import app.domains.knowledge.models  # noqa: F401

HEARTBEAT_INTERVAL_SEC = 5
IDLE_SLEEP_SEC = 0.4

logger = logging.getLogger(__name__)

Handler = Callable[[Session, Job], dict]

HANDLERS: dict[str, Handler] = {
    JobType.PARSE_MARKDOWN.value: handle_parse_markdown,
    JobType.PARSE_MINERU.value: handle_parse_mineru,
    JobType.EXTRACT_STRUCTURE.value: handle_extract_structure,
    JobType.GEN_PLAN.value: handle_gen_plan,
    JobType.GEN_OUTLINE.value: handle_gen_outline,
    JobType.GEN_OUTLINE_DIRECTIONS.value: handle_gen_outline_directions,
    JobType.GEN_OUTLINE_DIRECTION_ONE.value: handle_gen_outline_direction_one,
    JobType.GEN_OUTLINE_CHAPTER_PREVIEW.value: handle_gen_outline_chapter_preview,
    JobType.OUTLINE_AI_EXPAND.value: handle_outline_ai_expand,
    JobType.OUTLINE_AI_OPTIMIZE.value: handle_outline_ai_optimize,
    JobType.OUTLINE_AI_DIFF.value: handle_outline_ai_diff,
    JobType.WRITE_CHAPTERS.value: handle_write_chapters,
    JobType.REWRITE_CHAPTER.value: handle_rewrite_chapter,
    JobType.EXPORT_DOCX.value: handle_export_docx,
    JobType.AUDIT_EXTRACT_FRAMEWORK.value: handle_audit_extract_framework,
    JobType.AUDIT_CONTENT_QC.value: handle_audit_content_qc,
    JobType.ENRICH_KNOWLEDGE.value: handle_enrich_knowledge,
    JobType.PARSE_KNOWLEDGE.value: handle_parse_knowledge,
}


@contextmanager
def _lease_renewal(job_id: str, worker_id: str, lease_seconds: int) -> Iterator[None]:
    interval = max(30, lease_seconds // 3)
    stop = threading.Event()

    def _loop() -> None:
        while not stop.wait(interval):
            session = get_session_factory()()
            try:
                ok = JobRepository(session).renew_lease(job_id, worker_id, lease_seconds)
                if not ok:
                    logger.warning("lease renew rejected job=%s worker=%s", job_id, worker_id)
            finally:
                session.close()

    thread = threading.Thread(target=_loop, daemon=True, name=f"lease-{job_id[:8]}")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=interval + 5)


def process_one(db: Session, worker_id: str) -> bool:
    """认领并处理一条 Job；返回是否处理过。"""
    settings = get_settings()
    lease_seconds = settings.JOB_LEASE_SECONDS
    max_attempts = settings.JOB_MAX_ATTEMPTS
    repo = JobRepository(db)
    job = repo.claim_next(worker_id, lease_seconds)
    if job is None:
        return False

    handler = HANDLERS.get(job.type)
    if handler is None:
        repo.mark_failed(job, f"未知 Job 类型: {job.type}")
        logger.error("unsupported job type=%s id=%s", job.type, job.id)
        return True

    logger.info("running job id=%s type=%s attempt=%s", job.id, job.type, job.attempts)
    try:
        with _lease_renewal(job.id, worker_id, lease_seconds):
            result = handler(db, job)
        repo.mark_succeeded(job, json.dumps(result, ensure_ascii=False))
        logger.info("job succeeded id=%s", job.id)
    except (
        ParseJobError,
        PlanJobError,
        OutlineJobError,
        ChapterJobError,
        ExportJobError,
        AuditJobError,
        KnowledgeJobError,
    ) as exc:
        repo.mark_failed_or_retry(job, exc.message, max_attempts)
        logger.warning("job failed id=%s: %s", job.id, exc.message)
    except Exception as exc:  # noqa: BLE001 — 终端化，避免租约悬挂
        logger.exception("job crashed id=%s", job.id)
        repo.mark_failed_or_retry(job, f"内部错误: {type(exc).__name__}", max_attempts)
    return True


def run_once(worker_id: str | None = None) -> bool:
    """测试/同步入口：处理最多一条。"""
    init_db_engine()
    wid = worker_id or f"sync-{uuid.uuid4().hex[:8]}"
    session = get_session_factory()()
    try:
        return process_one(session, wid)
    finally:
        session.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = get_settings()
    init_db_engine()
    worker_id = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    logger.info(
        "Worker started id=%s env=%s sqlite=%s",
        worker_id,
        settings.APP_ENV,
        settings.SQLITE_PATH,
    )

    last_heartbeat = 0.0
    while True:
        session = get_session_factory()()
        try:
            did = process_one(session, worker_id)
        finally:
            session.close()

        now = time.time()
        if now - last_heartbeat >= HEARTBEAT_INTERVAL_SEC:
            logger.info("worker heartbeat id=%s", worker_id)
            last_heartbeat = now

        if not did:
            time.sleep(IDLE_SLEEP_SEC)


if __name__ == "__main__":
    main()
