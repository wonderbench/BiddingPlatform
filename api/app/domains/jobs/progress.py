"""Job 流式中间结果写入（供 SSE / 轮询读取）。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.jobs.repository import JobRepository


def publish_job_progress(
    db: Session,
    job: Job,
    payload: dict[str, Any],
    *,
    claim: ExecutionClaim,
) -> None:
    """RUNNING 态写入 partial result；失败静默（不打断生成主路径）。

    claim 必填：进度 CAS 要求认领代数一致（防旧执行者刷进度）。
    """
    body = dict(payload)
    body.setdefault("partial", True)
    try:
        JobRepository(db).set_running_progress(
            job,
            json.dumps(body, ensure_ascii=False),
            claim_generation=claim.claim_generation,
        )
    except Exception:  # noqa: BLE001 — 进度失败不影响正文落库
        db.rollback()


def merge_job_snapshot(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    **fields: object,
) -> dict[str, Any]:
    """合并写入 Job.result 累计快照；单调递增 snapshot_seq；保留 draft_* / run_id。"""
    existing: dict[str, Any] = {}
    try:
        parsed = json.loads(job.result_json or "{}")
        if isinstance(parsed, dict):
            existing = parsed
    except json.JSONDecodeError:
        existing = {}
    prev_seq = existing.get("snapshot_seq")
    try:
        seq = int(prev_seq) + 1 if prev_seq is not None else 1
    except (TypeError, ValueError):
        seq = 1
    merged = {
        **existing,
        **fields,
        "partial": True,
        "run_id": existing.get("run_id") or job.id,
        "snapshot_seq": seq,
    }
    publish_job_progress(db, job, merged, claim=claim)
    return merged


def merge_terminal_result(job: Job, result: dict[str, Any]) -> dict[str, Any]:
    """终态 result 并入已有快照，保留 run_id / snapshot_seq / publish_phase / draft_*。"""
    existing: dict[str, Any] = {}
    try:
        parsed = json.loads(job.result_json or "{}")
        if isinstance(parsed, dict):
            existing = parsed
    except json.JSONDecodeError:
        existing = {}
    keep_keys = (
        "run_id",
        "snapshot_seq",
        "publish_phase",
        "draft_directions",
        "draft_nodes",
        "coverage_report",
    )
    merged = {**existing, **result, "partial": False}
    for k in keep_keys:
        if k in existing and k not in result:
            merged[k] = existing[k]
    if "run_id" not in merged:
        merged["run_id"] = existing.get("run_id") or job.id
    return merged
