"""行为与用量日志写入（失败不阻断主路径）。"""

from __future__ import annotations

import json
import logging
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.admin.models import ActivityLog, UsageLog

logger = logging.getLogger(__name__)


def record_activity(
    db: Session,
    *,
    action: str,
    summary: str,
    actor_user_id: str | None = None,
    actor_username: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    project_id: str | None = None,
    detail: dict | None = None,
    ip: str | None = None,
) -> None:
    try:
        with db.begin_nested():
            db.add(
                ActivityLog(
                    id=str(uuid4()),
                    actor_user_id=actor_user_id,
                    actor_username=actor_username,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    project_id=project_id,
                    summary=summary[:256],
                    detail_json=json.dumps(detail, ensure_ascii=False) if detail else None,
                    ip=ip,
                )
            )
    except Exception:
        logger.exception("写入 activity_logs 失败 action=%s", action)


def record_usage(
    db: Session,
    *,
    user_id: str | None,
    username: str | None,
    operation: str,
    status: str,
    project_id: str | None = None,
    job_id: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    reasoning_tokens: int = 0,
    error_code: str | None = None,
    duration_ms: int | None = None,
    ttft_ms: int | None = None,
    est_cost_cny: float | None = None,
    prompt_key: str | None = None,
    prompt_version: str | None = None,
    retries: int = 0,
    fallback: str | None = None,
    rendered_prompt_hash: str | None = None,
    industry_profile: str | None = None,
    input_chars: int | None = None,
    output_chars: int | None = None,
    requested_max_tokens: int | None = None,
    finish_reason: str | None = None,
    validation_status: str | None = None,
    context_truncated: bool | None = None,
) -> None:
    try:
        with db.begin_nested():
            db.add(
                UsageLog(
                    id=str(uuid4()),
                    user_id=user_id,
                    username=username,
                    project_id=project_id,
                    job_id=job_id,
                    provider=provider,
                    model=model,
                    operation=operation,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    reasoning_tokens=int(reasoning_tokens or 0),
                    status=status,
                    error_code=error_code,
                    duration_ms=duration_ms,
                    ttft_ms=ttft_ms,
                    est_cost_cny=est_cost_cny,
                    prompt_key=prompt_key,
                    prompt_version=prompt_version,
                    retries=int(retries or 0),
                    fallback=fallback,
                    rendered_prompt_hash=rendered_prompt_hash,
                    industry_profile=industry_profile,
                    input_chars=input_chars,
                    output_chars=output_chars,
                    requested_max_tokens=requested_max_tokens,
                    finish_reason=finish_reason,
                    validation_status=validation_status,
                    context_truncated=context_truncated,
                )
            )
    except Exception:
        logger.exception("写入 usage_logs 失败 operation=%s", operation)
