"""Job 终态的域 finalizer：取消时清理入队前已占位的 busy 状态，失败时同步项目状态。

Worker 不会认领已 cancelled 的 Job，故必须在置 cancelled 的同一事务内清理。
"""

from __future__ import annotations

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.models import Job

logger = logging.getLogger(__name__)


def finalize_cancelled_job(db: Session, job: Job) -> None:
    """按 JobType 清理域侧 busy；未知类型 no-op。不 commit（由调用方 flush/commit）。"""
    job_type = job.type or ""
    try:
        if job_type == JobType.GEN_PLAN.value:
            _finalize_gen_plan(db, job)
        elif job_type == JobType.EXPORT_DOCX.value:
            _finalize_export_docx(db, job)
        elif job_type == JobType.AUDIT_EXTRACT_FRAMEWORK.value:
            _finalize_audit_extract(db, job)
        elif job_type == JobType.AUDIT_CONTENT_QC.value:
            _finalize_audit_qc(db, job)
        elif job_type in _PARSE_JOB_TYPES:
            _finalize_parse(db, job)
        elif job_type == JobType.PARSE_KNOWLEDGE.value:
            _finalize_parse_knowledge(db, job)
        elif job_type in (JobType.WRITE_CHAPTERS.value, JobType.REWRITE_CHAPTER.value):
            _finalize_write_or_rewrite(db, job)
        from app.domains.outline.write_lock import (
            is_outline_mutating_type,
            release_outline_write_lock_for_job,
        )

        if is_outline_mutating_type(job_type):
            release_outline_write_lock_for_job(
                db, job_type, job.id, job.project_id
            )
    except Exception:  # noqa: BLE001
        logger.exception(
            "cancel finalizer failed job_id=%s type=%s", job.id, job_type
        )


_PARSE_JOB_TYPES = (
    JobType.PARSE_MINERU.value,
    JobType.PARSE_MARKDOWN.value,
    JobType.EXTRACT_STRUCTURE.value,
)


def finalize_failed_job(db: Session, job: Job) -> None:
    """终态失败时同步域侧状态；目前仅解析需把项目从「待解析」改为「失败」。不 commit。"""
    try:
        if (job.type or "") in _PARSE_JOB_TYPES:
            _finalize_parse(db, job)
    except Exception:  # noqa: BLE001
        logger.exception("fail finalizer failed job_id=%s type=%s", job.id, job.type)


def _loads_dict(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _payload(job: Job) -> dict:
    return _loads_dict(job.payload_json)


def _finalize_gen_plan(db: Session, job: Job) -> None:
    """与 Worker 失败落库同一规则：恢复 prior 稿、清除 generating；已有部分草稿则保留并发草稿版本。"""
    from app.domains.plan.handlers import _mark_generation_failed
    from app.domains.plan.models import WritingPlan

    if not job.project_id:
        return
    plan = db.get(WritingPlan, job.project_id)
    # Worker 侧已落失败态（运行中取消）时不再重复处理，避免草稿版本被二次递增
    if plan is None or not bool(_loads_dict(plan.meta_json).get("generating")):
        return
    # 只清理本任务的占位：同项目另有进行中的规划任务时，generating 属于它
    other_active = db.scalar(
        select(Job.id).where(
            Job.project_id == job.project_id,
            Job.type == JobType.GEN_PLAN.value,
            Job.id != job.id,
            Job.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
        )
    )
    if other_active:
        return
    _mark_generation_failed(db, job.project_id, fail_reason="cancelled", commit=False)


def _finalize_export_docx(db: Session, job: Job) -> None:
    from app.domains.export.enums import ExportStatus
    from app.domains.export.handlers import _parse_export_items
    from app.domains.export.models import Export

    # 分册任务一次创建多条 Export，须全部终态化，否则其余分册永远停在排队中
    for item in _parse_export_items(_payload(job)):
        row = db.get(Export, item["export_id"])
        if row is None:
            continue
        if row.status in (ExportStatus.PENDING.value, ExportStatus.RUNNING.value):
            row.status = ExportStatus.FAILED.value
            row.error = job.error or "用户取消"


def _finalize_audit_extract(db: Session, job: Job) -> None:
    from app.domains.audit.enums import AuditProjectStatus
    from app.domains.audit.models import AuditProject

    project_id = _payload(job).get("project_id")
    if not project_id:
        return
    row = db.get(AuditProject, project_id)
    if row is None:
        return
    if row.status == AuditProjectStatus.PARSING.value:
        row.status = AuditProjectStatus.FAILED.value


def _finalize_audit_qc(db: Session, job: Job) -> None:
    from app.domains.audit.enums import AuditProjectStatus
    from app.domains.audit.models import AuditProject

    project_id = _payload(job).get("project_id")
    if not project_id:
        return
    row = db.get(AuditProject, project_id)
    if row is None:
        return
    if row.status == AuditProjectStatus.CHECKING.value:
        row.status = AuditProjectStatus.READY_CHECK.value


def _finalize_parse(db: Session, job: Job) -> None:
    from app.domains.parse.enums import ParseStatus
    from app.domains.projects.models import Project

    if not job.project_id:
        return
    # 另有进行中的解析任务时，项目状态归它；已成功或已手工补录的状态本就不是待解析，不会被覆盖
    other_active = db.scalar(
        select(Job.id).where(
            Job.project_id == job.project_id,
            Job.type.in_(_PARSE_JOB_TYPES),
            Job.id != job.id,
            Job.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
        )
    )
    if other_active:
        return
    project = db.get(Project, job.project_id)
    if project is None:
        return
    if project.parse_status in (ParseStatus.PENDING.value, ParseStatus.RUNNING.value):
        project.parse_status = ParseStatus.FAILED.value


def _finalize_parse_knowledge(db: Session, job: Job) -> None:
    from app.domains.knowledge.enums import KnowledgeStatus
    from app.domains.knowledge.models import KnowledgeItem

    item_id = _payload(job).get("knowledge_item_id")
    if not item_id:
        return
    item = db.get(KnowledgeItem, item_id)
    if item is None:
        return
    if item.status == KnowledgeStatus.PROCESSING.value:
        item.status = KnowledgeStatus.FAILED.value


def _finalize_write_or_rewrite(db: Session, job: Job) -> None:
    """pending 通常无 generating；强制取消 running 时回退 generating。

    write_chapters 仅清理本 Job payload.node_ids 覆盖的章节，避免误清并存 Job。
    """
    from app.domains.chapters.enums import ChapterStatus
    from app.domains.chapters.models import Chapter

    if not job.project_id:
        return
    stmt = select(Chapter).where(
        Chapter.project_id == job.project_id,
        Chapter.status == ChapterStatus.GENERATING.value,
    )
    payload = _payload(job)
    if job.type == JobType.REWRITE_CHAPTER.value:
        chapter_id = payload.get("chapter_id")
        if chapter_id:
            stmt = stmt.where(Chapter.id == chapter_id)
    elif job.type == JobType.WRITE_CHAPTERS.value:
        node_ids = payload.get("node_ids")
        if isinstance(node_ids, list) and node_ids:
            ids = [str(x) for x in node_ids if str(x).strip()]
            if ids:
                stmt = stmt.where(Chapter.outline_node_id.in_(ids))
    for ch in db.scalars(stmt).all():
        ch.status = (
            ChapterStatus.DRAFT.value
            if (ch.content_md or "").strip()
            else ChapterStatus.EMPTY.value
        )
