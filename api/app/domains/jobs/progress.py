"""Job 流式中间结果写入（供 SSE / 轮询读取）。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository


def publish_job_progress(db: Session, job: Job, payload: dict[str, Any]) -> None:
    """RUNNING 态写入 partial result；失败静默（不打断生成主路径）。"""
    body = dict(payload)
    body.setdefault("partial", True)
    try:
        JobRepository(db).set_running_progress(job, json.dumps(body, ensure_ascii=False))
    except Exception:  # noqa: BLE001 — 进度失败不影响正文落库
        db.rollback()
