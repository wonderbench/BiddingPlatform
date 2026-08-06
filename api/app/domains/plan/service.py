"""写作规划用例。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.parse.models import ParseResult
from app.domains.plan.errors import PlanGenerateError, PlanNotFoundError
from app.domains.plan.models import WritingPlan
from app.domains.plan.repository import PlanRepository
from app.domains.plan.schemas import (
    PlanGenerateRequest,
    PlanGenerateResponse,
    PlanPublic,
    PlanSaveRequest,
)
from app.domains.projects.enums import ProjectStep
from app.domains.projects.errors import ProjectNotFoundError
from app.domains.projects.repository import ProjectRepository


class PlanService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)
        self._plans = PlanRepository(db)
        self._jobs = JobService(db)

    def generate(
        self,
        user_id: str,
        project_id: str,
        payload: PlanGenerateRequest,
    ) -> PlanGenerateResponse:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()

        if self._db.get(ParseResult, project_id) is None:
            raise PlanGenerateError("建议先完成招文解析或手动补录后再生成规划；也可直接手动编写并保存")

        if project.current_step == ProjectStep.DRAFT.value:
            project.current_step = ProjectStep.PLAN.value

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.GEN_PLAN.value,
                project_id=project_id,
                user_id=user_id,
                payload={"model_ref": payload.model_ref} if payload.model_ref else {},
            )
        )
        return PlanGenerateResponse(job_id=job.id)

    def get_plan(self, user_id: str, project_id: str) -> PlanPublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        row = self._plans.get(project_id)
        if row is None:
            raise PlanNotFoundError()
        return self._to_public(row)

    def save_plan(
        self,
        user_id: str,
        project_id: str,
        payload: PlanSaveRequest,
    ) -> PlanPublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()

        row = self._plans.get(project_id)
        if row is None:
            row = WritingPlan(
                project_id=project_id,
                content_md="",
                meta_json=None,
                model_ref=None,
                confirmed=False,
            )

        row.content_md = payload.content_md
        if payload.confirmed is not None:
            row.confirmed = payload.confirmed

        self._plans.upsert(row)
        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value):
            project.current_step = ProjectStep.PLAN.value
        self._db.commit()
        saved = self._plans.get(project_id)
        assert saved is not None
        return self._to_public(saved)

    def confirm_plan(self, user_id: str, project_id: str) -> PlanPublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        row = self._plans.get(project_id)
        if row is None:
            raise PlanNotFoundError()

        row.confirmed = True
        project.current_step = ProjectStep.OUTLINE.value
        self._db.commit()
        return self._to_public(row)

    @staticmethod
    def _to_public(row: WritingPlan) -> PlanPublic:
        return PlanPublic(
            project_id=row.project_id,
            content_md=row.content_md,
            model_ref=row.model_ref,
            confirmed=row.confirmed,
            updated_at=row.updated_at,
        )
