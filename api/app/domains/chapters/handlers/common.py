"""章节 Job 公共：异常、取消检测、节点标题与并行度配置。"""

from __future__ import annotations

import time

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.jobs.models import Job
from app.domains.outline.models import OutlineNode


PARSE_SNIPPET_LIMIT = 3000


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


USER_CANCEL_MESSAGE = "用户取消"


class ChapterJobError(Exception):
    """章节 Job 业务失败。retryable=False 表示确定性错误，勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _is_cancel_message(message: str) -> bool:
    return USER_CANCEL_MESSAGE in (message or "") or "用户取消" in (message or "")


def _node_path_titles(node: OutlineNode, nodes_map: dict[str, OutlineNode]) -> str:
    parts: list[str] = []
    cur: OutlineNode | None = node
    guard = 0
    while cur is not None and guard < 16:
        parts.append(cur.title)
        cur = nodes_map.get(cur.parent_id) if cur.parent_id else None
        guard += 1
    parts.reverse()
    return " / ".join(parts)


def _node_title(nodes: dict[str, OutlineNode], node_id: str) -> str:
    node = nodes.get(node_id)
    return node.title if node else "未命名章节"


def _job_cancel_requested(db: Session, job_id: str) -> bool:
    """从 DB 刷新后检查协作取消标记（仅在叶子循环间隙生效）。"""
    row = db.get(Job, job_id)
    if row is None:
        return False
    db.refresh(row)
    return bool(row.cancel_requested)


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
