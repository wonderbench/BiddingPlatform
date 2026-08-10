"""Worker：认领 Job 租约并按类型分发。"""

from __future__ import annotations

import json
import logging
import os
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
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository
from app.domains.chapters.handlers import ChapterJobError, handle_rewrite_chapter, handle_write_chapters
from app.domains.outline.handlers import (
    OutlineJobError,
    handle_alloc_word_length,
    handle_gen_outline,
    handle_gen_outline_chapter_preview,
    handle_gen_outline_direction_one,
    handle_gen_outline_directions,
    handle_gen_outline_pipeline,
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

logger = logging.getLogger(__name__)

Handler = Callable[[Session, Job, ExecutionClaim], dict]

HANDLERS: dict[str, Handler] = {
    JobType.PARSE_MARKDOWN.value: handle_parse_markdown,
    JobType.PARSE_MINERU.value: handle_parse_mineru,
    JobType.EXTRACT_STRUCTURE.value: handle_extract_structure,
    JobType.GEN_PLAN.value: handle_gen_plan,
    JobType.GEN_OUTLINE.value: handle_gen_outline,
    JobType.GEN_OUTLINE_DIRECTIONS.value: handle_gen_outline_directions,
    JobType.GEN_OUTLINE_DIRECTION_ONE.value: handle_gen_outline_direction_one,
    JobType.GEN_OUTLINE_CHAPTER_PREVIEW.value: handle_gen_outline_chapter_preview,
    JobType.GEN_OUTLINE_PIPELINE.value: handle_gen_outline_pipeline,
    JobType.OUTLINE_AI_EXPAND.value: handle_outline_ai_expand,
    JobType.OUTLINE_AI_OPTIMIZE.value: handle_outline_ai_optimize,
    JobType.OUTLINE_AI_DIFF.value: handle_outline_ai_diff,
    JobType.ALLOC_WORD_LENGTH.value: handle_alloc_word_length,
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
                    from app.domains.jobs.fencing import mark_lease_lost

                    logger.warning("lease renew rejected job=%s worker=%s", job_id, worker_id)
                    mark_lease_lost(job_id)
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
    from app.domains.jobs.fencing import (
        ExecutionClaim,
        LeaseLostError,
        clear_lease_lost,
        is_lease_lost,
    )

    settings = get_settings()
    lease_seconds = settings.JOB_LEASE_SECONDS
    max_attempts = settings.JOB_MAX_ATTEMPTS
    repo = JobRepository(db)
    job = repo.claim_next(worker_id, lease_seconds)
    if job is None:
        return False

    clear_lease_lost(job.id)
    claim = ExecutionClaim.from_job(job)
    claim_gen = claim.claim_generation

    handler = HANDLERS.get(job.type)
    if handler is None:
        repo.mark_failed(
            job, f"未知 Job 类型: {job.type}", claim_generation=claim_gen
        )
        logger.error("unsupported job type=%s id=%s", job.type, job.id)
        return True

    from app.domains.outline.write_lock import (
        assert_outline_lock_holder,
        is_outline_mutating_type,
    )

    if is_outline_mutating_type(job.type):
        try:
            assert_outline_lock_holder(db, job.project_id, job.id)
        except LeaseLostError as exc:
            # 已请求取消时优先「用户取消」，避免误报写锁易主掩盖取消语义
            msg = (
                "用户取消"
                if bool(getattr(job, "cancel_requested", False))
                else exc.message
            )
            logger.warning(
                "skip outline job without write lock id=%s: %s", job.id, msg
            )
            repo.mark_cancelled(job, msg, claim_generation=claim_gen)
            return True

    logger.info(
        "running job id=%s type=%s attempt=%s claim_gen=%s",
        job.id,
        job.type,
        job.attempts,
        claim_gen,
    )
    try:
        with _lease_renewal(job.id, worker_id, lease_seconds):
            result = handler(db, job, claim)
        if is_lease_lost(job.id):
            logger.error("discard job result after lease loss id=%s", job.id)
            return True
        # 终态前再探活：租约易主则 mark_succeeded 无行更新
        if not repo.renew_lease(job.id, worker_id, lease_seconds):
            logger.error("discard job result: lease probe failed id=%s", job.id)
            return True
        formal = bool(isinstance(result, dict) and result.get("formal_published"))
        # 成功前再读取消标志：未 formal 则取消；已 formal 则仍标 succeeded
        db.refresh(job)
        if job.cancel_requested and not formal:
            repo.mark_cancelled(
                job, "用户取消", claim_generation=claim_gen
            )
            logger.info("job cancelled before success mark id=%s", job.id)
            return True
        # 部分失败语义：仍 succeeded，但 result 带 errors / outcome
        if isinstance(result, dict) and result.get("errors") and result.get("written", 0) > 0:
            result = {**result, "outcome": "succeeded_with_errors"}
        elif isinstance(result, dict) and "outcome" not in result:
            result = {**result, "outcome": "succeeded"}
        if formal and job.cancel_requested and isinstance(result, dict):
            result = {**result, "cancel_requested_after_publish": True}
        if isinstance(result, dict):
            from app.domains.jobs.progress import merge_terminal_result

            result = merge_terminal_result(job, result)
        ok = repo.mark_succeeded(
            job,
            json.dumps(result, ensure_ascii=False),
            claim_generation=claim_gen,
            allow_cancel_requested=formal,
        )
        if not ok:
            db.refresh(job)
            # CAS 失败且非 formal：避免悬挂 running+cancel_requested
            if job.cancel_requested:
                repo.mark_cancelled(
                    job, "用户取消", claim_generation=claim_gen
                )
                logger.info("job cancelled after succeed CAS miss id=%s", job.id)
            else:
                logger.error("mark_succeeded CAS miss id=%s", job.id)
            return True
        logger.info("job succeeded id=%s", job.id)
    except LeaseLostError as exc:
        # 丢弃 Handler 未提交脏写，避免后续同 Session 误提交
        db.rollback()
        logger.warning("job aborted lease lost id=%s: %s", job.id, exc.message)
    except (
        ParseJobError,
        PlanJobError,
        OutlineJobError,
        ChapterJobError,
        ExportJobError,
        AuditJobError,
        KnowledgeJobError,
    ) as exc:
        job_id = job.id
        # 先 rollback：脏 ORM 不得随 mark_failed commit 落库
        db.rollback()
        job = db.get(Job, job_id)
        if job is None:
            logger.error("job row missing after rollback id=%s", job_id)
            clear_lease_lost(job_id)
            return True
        if is_lease_lost(job.id):
            logger.warning("skip fail mark after lease loss id=%s", job.id)
        else:
            # 确定性业务错误（如 finish_length）原样重试无意义
            retryable = getattr(exc, "retryable", True)
            msg = getattr(exc, "message", str(exc))
            # 取消优先：即使 retryable=False 也置 cancelled，勿标 failed
            if bool(getattr(job, "cancel_requested", False)) or "用户取消" in (msg or ""):
                repo.mark_cancelled(
                    job, msg or "用户取消", claim_generation=claim_gen
                )
            elif retryable is False:
                repo.mark_failed(job, msg, claim_generation=claim_gen)
            else:
                repo.mark_failed_or_retry(
                    job, msg, max_attempts, claim_generation=claim_gen
                )
            logger.warning("job failed id=%s: %s", job.id, msg)
    except Exception as exc:  # noqa: BLE001 — 终端化，避免租约悬挂
        job_id = job.id
        logger.exception("job crashed id=%s", job.id)
        db.rollback()
        job = db.get(Job, job_id)
        if job is None:
            logger.error("job row missing after crash rollback id=%s", job_id)
        elif not is_lease_lost(job.id):
            repo.mark_failed_or_retry(
                job,
                f"内部错误: {type(exc).__name__}",
                max_attempts,
                claim_generation=claim_gen,
            )
    finally:
        clear_lease_lost(job.id if job is not None else "")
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


def _run_loop(slot: int = 0) -> None:
    settings = get_settings()
    init_db_engine()
    idle_sleep = max(0.05, float(settings.JOB_WORKER_IDLE_SLEEP_SEC))
    worker_id = f"{socket.gethostname()}-{os.getpid()}-{slot}-{uuid.uuid4().hex[:6]}"
    logger.info(
        "Worker started id=%s env=%s sqlite=%s slot=%s",
        worker_id,
        settings.APP_ENV,
        settings.SQLITE_PATH,
        slot,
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
            from app.domains.admin.heartbeat import write_worker_heartbeat

            write_worker_heartbeat(worker_id=worker_id)
            last_heartbeat = now

        if not did:
            time.sleep(idle_sleep)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = get_settings()
    engine = init_db_engine()
    from app.core.schema_revision import (
        assert_no_demo_seed_users,
        assert_runtime_secrets,
        assert_schema_at_head,
        ensure_demo_seed_users,
    )

    cred_key = (settings.CREDENTIAL_ENCRYPTION_KEY or "").strip()
    if not cred_key and settings.APP_ENV.lower() in ("dev", "test"):
        cred_key = settings.SECRET_KEY
    assert_runtime_secrets(
        app_env=settings.APP_ENV,
        secret_key=settings.SECRET_KEY,
        credential_key=cred_key,
    )
    assert_schema_at_head(engine, enabled=settings.SCHEMA_REVISION_CHECK)
    assert_no_demo_seed_users(
        engine,
        app_env=settings.APP_ENV,
        allow_demo_seeds=settings.ALLOW_DEMO_SEED_USERS,
    )
    ensure_demo_seed_users(
        engine,
        app_env=settings.APP_ENV,
        allow_demo_seeds=settings.ALLOW_DEMO_SEED_USERS,
    )

    try:
        from app.core.db import get_session_factory
        from app.domains.outline.write_lock import reconcile_stale_outline_write_locks

        SessionLocal = get_session_factory()
        with SessionLocal() as session:
            n = reconcile_stale_outline_write_locks(session)
            if n:
                logger.info("worker startup cleared stale outline locks count=%s", n)
    except Exception:
        logger.exception("worker startup outline lock reconcile failed")

    n = max(1, min(4, int(settings.JOB_WORKER_PROCESSES)))
    if n == 1:
        _run_loop(0)
        return

    # 同进程多线程认领：LLM I/O 可并行，租约保证同一 Job 不被双消费
    # （避免 macOS spawn 多进程在 -m 启动下静默挂死）
    logger.info("spawning %s worker threads", n)
    threads: list[threading.Thread] = []
    for slot in range(n):
        t = threading.Thread(target=_run_loop, args=(slot,), name=f"job-worker-{slot}", daemon=False)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
