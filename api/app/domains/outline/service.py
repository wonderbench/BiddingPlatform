"""方案目录用例。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.errors import (
    OutlineBusyError,
    OutlineGenerateError,
)
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.schemas import (
    OutlineAiDiffRequest,
    OutlineAiExpandRequest,
    OutlineAiOptimizeRequest,
    OutlineGenerateRequest,
    OutlineGenerateResponse,
    OutlineTreePublic,
)
from app.domains.outline.tree import build_tree
from app.domains.outline.write_lock import (
    acquire_outline_write_lock,
)
from app.domains.parse.models import ParseResult
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep
from app.domains.projects.models import Project
from app.domains.outline.service_directions import OutlineDirectionMixin
from app.domains.outline.service_tree import OutlineTreeMixin, _validate_outline_parent_refs  # noqa: F401
from app.domains.outline.service_word_length import OutlineWordLengthMixin


class OutlineService(OutlineDirectionMixin, OutlineTreeMixin, OutlineWordLengthMixin):
    def __init__(self, db: Session) -> None:
        self._db = db
        self._outline = OutlineRepository(db)
        self._jobs = JobService(db)

    def _tree_public(self, project_id: str, project) -> OutlineTreePublic:
        flat = self._outline.list_flat(project_id)
        roots = build_tree(flat, self._outline.loads_score_refs) if flat else []
        confirmed = project.current_step in (
            ProjectStep.WRITE.value,
            ProjectStep.EXPORT.value,
        )
        return OutlineTreePublic(
            project_id=project_id,
            nodes=roots,
            confirmed=confirmed,
            revision=int(getattr(project, "outline_revision", 1) or 1),
        )

    def _enqueue_mutating_job(self, payload: JobCreateInput) -> object:
        """创建 mutating Job 并同事务占目录写锁；冲突抛 OutlineBusyError。"""
        job = self._jobs.create_job(payload, commit=False)
        if not job.project_id:
            self._db.commit()
            return job
        # 幂等复用已有 Job 时勿重复占锁
        from app.domains.outline.models import ProjectOutlineWriteLock

        existing_lock = self._db.get(ProjectOutlineWriteLock, job.project_id)
        if existing_lock is not None and existing_lock.job_id == job.id:
            self._db.commit()
            return job
        acquire_outline_write_lock(self._db, job.project_id, job.id)
        self._db.commit()
        return job

    def _ensure_outline_replace_idle(self, project_id: str) -> None:
        """整树/方向覆盖类 Job 互斥：已有进行中则拒绝再投递。"""
        from app.domains.jobs.repository import JobRepository
        from app.domains.outline.constants import OUTLINE_REPLACE_BUSY_JOB_TYPES

        busy = JobRepository(self._db).list_active_for_project(
            project_id,
            OUTLINE_REPLACE_BUSY_JOB_TYPES,
        )
        if busy:
            raise OutlineBusyError("目录生成任务进行中，请稍后再试")

    def generate(
        self,
        user: User,
        project_id: str,
        payload: OutlineGenerateRequest,
    ) -> OutlineGenerateResponse:
        project = assert_project_access(self._db, user, project_id, write=True)

        if self._db.get(ParseResult, project_id) is None:
            raise OutlineGenerateError("建议先完成招文解析；也可手动编写目录并保存")

        self._ensure_outline_replace_idle(project_id)

        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value, ProjectStep.PLAN.value):
            project.current_step = ProjectStep.OUTLINE.value

        job_payload: dict = {}
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref
        from app.integrations.llm.prompts import build_prompt_snapshot

        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "outline.generate",
            biz_type=getattr(project, "biz_type", None),
            biz_subtype=getattr(project, "biz_subtype", None),
            biz_detail=getattr(project, "biz_detail", None),
        )
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.GEN_OUTLINE.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def ai_expand(
        self,
        user: User,
        project_id: str,
        payload: OutlineAiExpandRequest,
    ) -> OutlineGenerateResponse:
        assert_project_access(self._db, user, project_id, write=True)
        node = self._outline.get_node(project_id, payload.node_id)
        if node is None:
            raise OutlineGenerateError("目录节点不存在")
        if payload.mode == "add_child" and node.level >= 6:
            raise OutlineGenerateError("已达最大层级，无法增加子节点")
        from app.integrations.llm.prompts import build_prompt_snapshot

        project = self._db.get(Project, project_id)
        job_payload = payload.model_dump(mode="json")
        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "outline.ai_edit",
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.OUTLINE_AI_EXPAND.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def ai_optimize(
        self,
        user: User,
        project_id: str,
        payload: OutlineAiOptimizeRequest,
    ) -> OutlineGenerateResponse:
        assert_project_access(self._db, user, project_id, write=True)
        if self._outline.get_node(project_id, payload.node_id) is None:
            raise OutlineGenerateError("目录节点不存在")
        from app.integrations.llm.prompts import build_prompt_snapshot

        project = self._db.get(Project, project_id)
        job_payload = payload.model_dump(mode="json")
        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "outline.ai_edit",
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.OUTLINE_AI_OPTIMIZE.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def ai_diff(
        self,
        user: User,
        project_id: str,
        payload: OutlineAiDiffRequest,
    ) -> OutlineGenerateResponse:
        assert_project_access(self._db, user, project_id, write=True)
        if payload.node_id:
            if self._outline.get_node(project_id, payload.node_id) is None:
                raise OutlineGenerateError("目录节点不存在")
        elif not self._outline.list_flat(project_id):
            raise OutlineGenerateError("目录为空，无法差异化")
        from app.integrations.llm.prompts import build_prompt_snapshot

        project = self._db.get(Project, project_id)
        job_payload = payload.model_dump(mode="json")
        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "outline.ai_edit",
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.OUTLINE_AI_DIFF.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)
