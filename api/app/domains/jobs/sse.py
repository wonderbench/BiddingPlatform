"""Job 状态 SSE 推送。"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus
from app.domains.jobs.errors import JobNotFoundError
from app.domains.jobs.service import JobService

_TERMINAL = frozenset(
    {
        JobStatus.SUCCEEDED.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELLED.value,
    }
)
# 流式中间 result 也要尽快推到前端；过长会掩盖 token/段落落库
_POLL_INTERVAL_SEC = 0.3
# 正文批量撰写可达数十分钟；与前端长 Job 等待对齐
_MAX_WAIT_SEC = 7200.0


def iter_job_status_events(db: Session, user_id: str, job_id: str) -> Iterator[str]:
    """轮询 DB 并以 SSE data 行推送任务状态与中间 result，直至终端态或超时。

    闲置时定期发注释心跳，降低经 Nginx 等反代被掐断的概率。
    """
    started = time.monotonic()
    last_fingerprint: str | None = None
    last_ping = started
    while True:
        public = JobService(db).get_job_for_user(user_id, job_id)
        payload = public.model_dump(mode="json")
        status = public.status
        # 状态或流式 result 任一变化即推送（含 partial nodes / stream_text）
        fingerprint = f"{status}|{public.updated_at.isoformat()}|{json.dumps(public.result, ensure_ascii=False, sort_keys=True) if public.result is not None else ''}"
        if fingerprint != last_fingerprint:
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            last_fingerprint = fingerprint
            last_ping = time.monotonic()
        if status in _TERMINAL:
            break
        if time.monotonic() - started > _MAX_WAIT_SEC:
            break
        now = time.monotonic()
        if now - last_ping >= 15.0:
            yield ": ping\n\n"
            last_ping = now
        time.sleep(_POLL_INTERVAL_SEC)
        db.expire_all()
