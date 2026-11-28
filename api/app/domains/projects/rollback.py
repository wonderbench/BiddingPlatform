"""项目步骤回退（§4.2）：快照 → 取消 Job + 清理下游 + 步骤回写 + 事件。

快照可经 `snapshots.ProjectSnapshotService.restore` 一键恢复。
"""

from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter
from app.domains.jobs.enums import JobStatus, JobType
from app.domains.jobs.repository import JobRepository
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.plan.models import WritingPlan
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, regress_project_step, step_rank
from app.domains.projects.errors import ProjectRollbackError
from app.domains.projects.schemas import ProjectRollbackRequest, ProjectRollbackResponse
from app.domains.projects.snapshots import write_snapshot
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
        """先落不可变 JSON 快照（全列），工作表清理不再是唯一副本；可经快照恢复。"""
        return write_snapshot(
            self._db,
            project_id,
            from_step=from_step,
            to_step=to_step,
            actor_user_id=actor_user_id,
            reason="rollback",
        )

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
