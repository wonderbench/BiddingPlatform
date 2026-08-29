"""项目步骤回退（§4.2）：快照 → 取消 Job + 清理下游 + 步骤回写 + 事件。"""

from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter, ChapterImageRef, ChapterKnowledgeEvidence
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.repository import JobRepository
from app.domains.outline.models import OutlineDirection, OutlineNode, OutlineNodeKnowledgeRef
from app.domains.plan.models import WritingPlan
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, regress_project_step, step_rank
from app.domains.projects.errors import ProjectRollbackError
from app.domains.projects.models import ProjectRevisionSnapshot
from app.domains.projects.schemas import ProjectRollbackRequest, ProjectRollbackResponse
from app.domains.projects.step_events import append_step_event

from app.domains.outline.constants import OUTLINE_MUTATING_JOB_TYPES

# 写标流水线相关 Job；回退时一律协作取消（含解析/导出，防回退后旧任务写回）
_PIPELINE_JOB_TYPES = [
    JobType.PARSE_MINERU.value,
    JobType.PARSE_MARKDOWN.value,
    JobType.EXTRACT_STRUCTURE.value,
    JobType.GEN_PLAN.value,
    *OUTLINE_MUTATING_JOB_TYPES,
    JobType.WRITE_CHAPTERS.value,
    JobType.REWRITE_CHAPTER.value,
    JobType.EXPORT_DOCX.value,
]


class ProjectRollbackService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._jobs = JobRepository(db)

    def rollback(
        self,
        user: User,
        project_id: str,
        payload: ProjectRollbackRequest,
        *,
        commit: bool = True,
    ) -> ProjectRollbackResponse:
        project = assert_project_access(self._db, user, project_id, write=True)
        target = payload.to
        from_step = project.current_step or ProjectStep.EXTRACT.value
        next_step = regress_project_step(from_step, target)
        if next_step != target:
            raise ProjectRollbackError(
                f"当前步骤为「{from_step}」，不能回退到「{target}」"
            )

        snapshot_id = self._write_snapshot(
            project_id, from_step=from_step, to_step=target, actor_user_id=user.id
        )

        cancelled = self._cancel_pipeline_jobs(project_id)
        cleared_chapters = 0
        cleared_outline = False
        cleared_plan = False

        # write/export → outline：清空正文，保留目录
        if step_rank(from_step) >= step_rank(ProjectStep.WRITE.value) and step_rank(
            target
        ) <= step_rank(ProjectStep.OUTLINE.value):
            cleared_chapters = self._clear_chapters(project_id)

        # → plan 或更早：清空目录与方向（正文已清或一并清）
        if step_rank(target) <= step_rank(ProjectStep.PLAN.value):
            if cleared_chapters == 0:
                cleared_chapters = self._clear_chapters(project_id)
            self._clear_outline(project_id)
            cleared_outline = True

        # → extract：清空规划稿
        if step_rank(target) <= step_rank(ProjectStep.EXTRACT.value):
            cleared_plan = self._clear_plan(project_id)

        project.current_step = target
        summary = {
            "cancelled_jobs": cancelled,
            "cleared_chapters": cleared_chapters,
            "cleared_outline": cleared_outline,
            "cleared_plan": cleared_plan,
            "snapshot_id": snapshot_id,
        }
        append_step_event(
            self._db,
            project_id=project_id,
            from_step=from_step,
            to_step=target,
            reason="rollback",
            actor_user_id=user.id,
            summary=summary,
        )
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.rollback",
            resource_type="project",
            resource_id=project_id,
            project_id=project_id,
            summary=f"回退 {from_step} → {target}",
        )
        if commit:
            self._db.commit()
        else:
            self._db.flush()
        return ProjectRollbackResponse(
            project_id=project_id,
            from_step=from_step,
            to_step=target,
            cancelled_jobs=cancelled,
            cleared_chapters=cleared_chapters,
            cleared_outline=cleared_outline,
            cleared_plan=cleared_plan,
            snapshot_id=snapshot_id,
        )

    def _write_snapshot(
        self,
        project_id: str,
        *,
        from_step: str,
        to_step: str,
        actor_user_id: str,
    ) -> str:
        """先落不可变 JSON 快照，工作表清理不再是唯一副本。"""
        nodes = list(
            self._db.scalars(select(OutlineNode).where(OutlineNode.project_id == project_id))
        )
        directions = list(
            self._db.scalars(
                select(OutlineDirection).where(OutlineDirection.project_id == project_id)
            )
        )
        chapters = list(
            self._db.scalars(select(Chapter).where(Chapter.project_id == project_id))
        )
        plan = self._db.get(WritingPlan, project_id)
        payload = {
            "plan": None
            if plan is None
            else {
                "content_md": plan.content_md,
                "meta_json": plan.meta_json,
                "model_ref": plan.model_ref,
                "confirmed": plan.confirmed,
                "revision": plan.revision,
            },
            "outline_nodes": [
                {
                    "id": n.id,
                    "parent_id": n.parent_id,
                    "title": n.title,
                    "level": n.level,
                    "target_words": n.target_words,
                    "word_length_basis": n.word_length_basis,
                    "sort": n.sort,
                    "chapter_key": n.chapter_key,
                    "score_refs_json": n.score_refs_json,
                    "write_meta_json": n.write_meta_json,
                    "knowledge_mode": n.knowledge_mode,
                }
                for n in nodes
            ],
            "directions": [
                {
                    "id": d.id,
                    "sort": d.sort,
                    "title": d.title,
                    "content_md": d.content_md,
                    "catalog_style": d.catalog_style,
                    "catalog_level": d.catalog_level,
                    "extra_require": d.extra_require,
                    "preview_json": d.preview_json,
                    "chapter_key": d.chapter_key,
                }
                for d in directions
            ],
            "chapters": [
                {
                    "id": c.id,
                    "outline_node_id": c.outline_node_id,
                    "content_md": c.content_md,
                    "status": c.status,
                    "model_used": c.model_used,
                    "knowledge_hits_json": c.knowledge_hits_json,
                    "knowledge_unused_reason": c.knowledge_unused_reason,
                    "version": c.version,
                }
                for c in chapters
            ],
            "node_knowledge_refs": [
                {
                    "outline_node_id": r.outline_node_id,
                    "knowledge_item_id": r.knowledge_item_id,
                    "sort_order": r.sort_order,
                    "selected_by": r.selected_by,
                }
                for r in (
                    self._db.scalars(
                        select(OutlineNodeKnowledgeRef).where(
                            OutlineNodeKnowledgeRef.outline_node_id.in_([n.id for n in nodes])
                        )
                    ).all()
                    if nodes
                    else []
                )
            ],
            "chapter_image_refs": [
                {
                    "id": r.id,
                    "chapter_id": r.chapter_id,
                    "image_id": r.image_id,
                    "alt": r.alt,
                }
                for r in (
                    self._db.scalars(
                        select(ChapterImageRef).where(
                            ChapterImageRef.chapter_id.in_([c.id for c in chapters])
                        )
                    ).all()
                    if chapters
                    else []
                )
            ],
            "chapter_knowledge_evidence": [
                {
                    "id": r.id,
                    "chapter_id": r.chapter_id,
                    "job_id": r.job_id,
                    "chapter_version": r.chapter_version,
                    "knowledge_item_id": r.knowledge_item_id,
                    "knowledge_title_snapshot": r.knowledge_title_snapshot,
                    "chunk_id": r.chunk_id,
                    "heading_path": r.heading_path,
                    "retrieval_mode": r.retrieval_mode,
                    "item_content_hash": r.item_content_hash,
                    "excerpt_text": r.excerpt_text,
                    "excerpt_hash": r.excerpt_hash,
                    "prompt_order": r.prompt_order,
                    "retriever_version": r.retriever_version,
                    "knowledge_revision": r.knowledge_revision,
                }
                for r in (
                    self._db.scalars(
                        select(ChapterKnowledgeEvidence).where(
                            ChapterKnowledgeEvidence.chapter_id.in_([c.id for c in chapters])
                        )
                    ).all()
                    if chapters
                    else []
                )
            ],
        }
        snap = ProjectRevisionSnapshot(
            id=str(uuid4()),
            project_id=project_id,
            from_step=from_step,
            to_step=to_step,
            actor_user_id=actor_user_id,
            payload_json=json.dumps(payload, ensure_ascii=False),
        )
        self._db.add(snap)
        self._db.flush()
        return snap.id

    def _cancel_pipeline_jobs(self, project_id: str) -> int:
        from app.domains.jobs.cancel_finalize import finalize_cancelled_job

        active = self._jobs.list_active_for_project(project_id, _PIPELINE_JOB_TYPES)
        n = 0
        for job in active:
            job.cancel_requested = True
            job.status = JobStatus.CANCELLED.value
            job.error = "用户取消"
            job.result_json = '{"outcome":"cancelled"}'
            job.lease_owner = None
            job.lease_until = None
            # 强制取消含 running：须同步清 generating / export pending 等
            finalize_cancelled_job(self._db, job)
            n += 1
        self._db.flush()
        return n

    def _clear_chapters(self, project_id: str) -> int:
        rows = list(
            self._db.scalars(select(Chapter).where(Chapter.project_id == project_id)).all()
        )
        for row in rows:
            row.content_md = ""
            row.status = ChapterStatus.EMPTY.value
            row.model_used = None
            row.knowledge_hits_json = None
            row.version = int(row.version or 1) + 1
        self._db.flush()
        return len(rows)

    def _clear_outline(self, project_id: str) -> None:
        # 工作副本删除前已写入 snapshot；查询路径仍只看现行行
        self._db.execute(delete(Chapter).where(Chapter.project_id == project_id))
        self._db.execute(
            delete(OutlineDirection).where(OutlineDirection.project_id == project_id)
        )
        self._db.execute(delete(OutlineNode).where(OutlineNode.project_id == project_id))
        self._db.flush()

    def _clear_plan(self, project_id: str) -> bool:
        plan = self._db.get(WritingPlan, project_id)
        if plan is None:
            return False
        plan.content_md = ""
        plan.confirmed = False
        plan.model_ref = None
        plan.revision = int(getattr(plan, "revision", 1) or 1) + 1
        meta = plan.meta_json
        # 保留目录配置键，清生成态
        if meta:
            try:
                data = json.loads(meta)
            except json.JSONDecodeError:
                data = {}
            if isinstance(data, dict):
                for key in (
                    "generating",
                    "draft_md",
                    "prior_content_md",
                    "failed",
                    "truncated",
                ):
                    data.pop(key, None)
                plan.meta_json = json.dumps(data, ensure_ascii=False) if data else None
        self._db.flush()
        return True
