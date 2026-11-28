"""目录 Job 共享：异常、检查点、取消与租约辅助。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.progress import merge_job_snapshot
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm.base import LlmError
from app.integrations.llm.credentials import resolve_llm_for_user


logger = logging.getLogger("app.domains.outline.handlers")

# 弹窗流式：阈值低于写章，优先首字可见
_DIR_STREAM_MIN_CHARS = 48


_DIR_STREAM_MIN_SEC = 0.25


_PREVIEW_STREAM_MIN_SEC = 0.35


class OutlineJobError(Exception):
    """目录 Job 业务失败。retryable=False 表示确定性错误（如 finish_length），勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _checkpoint(db: Session, job: Job, claim: ExecutionClaim, **fields: object) -> None:
    """合并写入 Job.result 完整累计快照；单调递增 snapshot_seq。"""
    merge_job_snapshot(db, job, claim, **fields)


def _raise_if_cancelled(db: Session, job: Job) -> None:
    """取消协作：retryable=True，Worker 走 mark_cancelled。"""
    db.refresh(job)
    if job.cancel_requested:
        raise OutlineJobError("用户取消", retryable=True)


def _make_stream_abort(db: Session, job: Job, *, min_interval_sec: float = 0.35):
    """同 Session 节流探测 cancel_requested，供流式 should_abort。"""
    last_check = 0.0

    def should_abort() -> bool:
        nonlocal last_check
        now = time.monotonic()
        if now - last_check < min_interval_sec:
            return False
        last_check = now
        db.refresh(job)
        return bool(job.cancel_requested)

    return should_abort


def _make_job_id_abort(job_id: str, *, min_interval_sec: float = 0.5):
    """独立短会话探测取消，供线程池内 HTTP 使用（勿复用主线程 Session）。"""
    last_check = 0.0

    def should_abort() -> bool:
        nonlocal last_check
        now = time.monotonic()
        if now - last_check < min_interval_sec:
            return False
        last_check = now
        from app.core.db import get_session_factory

        session = get_session_factory()()
        try:
            row = session.get(Job, job_id)
            return bool(row and row.cancel_requested)
        finally:
            session.close()

    return should_abort


def _read_job_result_dict(job: Job) -> dict:
    try:
        parsed = json.loads(job.result_json or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _effective_payload(payload: dict, prompt_snapshot_override: dict | None) -> dict:
    if prompt_snapshot_override is None:
        return payload
    merged = dict(payload)
    merged["prompt_snapshot"] = prompt_snapshot_override
    return merged


def _biz_from_snapshot(snapshot, fallback) -> tuple[str | None, str | None, str | None]:
    """快照有行业字段则用之，否则回退当前项目。"""
    if snapshot.resolved_at_execution:
        return fallback.biz_type, fallback.biz_subtype, fallback.biz_detail
    return (
        snapshot.biz_type if snapshot.biz_type is not None else fallback.biz_type,
        snapshot.biz_subtype if snapshot.biz_subtype is not None else fallback.biz_subtype,
        snapshot.biz_detail if snapshot.biz_detail is not None else fallback.biz_detail,
    )


def _resolve_llm(db: Session, user_id: str, job: Job, payload: dict) -> tuple:
    model_ref_override = payload.get("model_ref")
    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.write_model_ref if defaults else None
    if not default_ref and defaults:
        default_ref = defaults.plan_model_ref
    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc
    return resolved
