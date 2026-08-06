"""方案目录用例。"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.errors import OutlineGenerateError, OutlineNotFoundError
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.schemas import (
    OutlineGenerateRequest,
    OutlineGenerateResponse,
    OutlineNodeInput,
    OutlineNodePublic,
    OutlineReplaceRequest,
    OutlineTreePublic,
)
from app.domains.outline.models import OutlineNode
from app.domains.outline.tree import build_tree
from app.domains.parse.models import ParseResult
from app.domains.projects.enums import ProjectStep
from app.domains.projects.errors import ProjectNotFoundError
from app.domains.projects.repository import ProjectRepository
from app.domains.chapters.service import ChapterService


class OutlineService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)
        self._outline = OutlineRepository(db)
        self._jobs = JobService(db)

    def generate(
        self,
        user_id: str,
        project_id: str,
        payload: OutlineGenerateRequest,
    ) -> OutlineGenerateResponse:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()

        if self._db.get(ParseResult, project_id) is None:
            raise OutlineGenerateError("建议先完成招文解析；也可手动编写目录并保存")

        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value, ProjectStep.PLAN.value):
            project.current_step = ProjectStep.OUTLINE.value

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.GEN_OUTLINE.value,
                project_id=project_id,
                user_id=user_id,
                payload={"model_ref": payload.model_ref} if payload.model_ref else {},
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def get_outline(self, user_id: str, project_id: str) -> OutlineTreePublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise OutlineNotFoundError()
        roots = build_tree(flat, self._outline.loads_score_refs)
        confirmed = project.current_step in (
            ProjectStep.WRITE.value,
            ProjectStep.EXPORT.value,
        )
        return OutlineTreePublic(project_id=project_id, nodes=roots, confirmed=confirmed)

    def replace_outline(
        self,
        user_id: str,
        project_id: str,
        payload: OutlineReplaceRequest,
    ) -> OutlineTreePublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()

        resolved_nodes: list[OutlineNode] = []
        for idx, item in enumerate(payload.nodes):
            resolved_nodes.append(
                OutlineNode(
                    id=item.id or str(uuid4()),
                    project_id=project_id,
                    parent_id=item.parent_id,
                    title=item.title.strip(),
                    level=item.level,
                    target_words=item.target_words,
                    sort=item.sort if item.sort else idx,
                    score_refs_json=self._outline.dumps_score_refs(item.score_refs),
                )
            )

        self._outline.replace_all(project_id, resolved_nodes)

        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value, ProjectStep.PLAN.value):
            project.current_step = ProjectStep.OUTLINE.value

        self._db.commit()
        flat = self._outline.list_flat(project_id)
        if not flat:
            return OutlineTreePublic(project_id=project_id, nodes=[], confirmed=False)
        roots = build_tree(flat, self._outline.loads_score_refs)
        confirmed = project.current_step in (
            ProjectStep.WRITE.value,
            ProjectStep.EXPORT.value,
        )
        return OutlineTreePublic(project_id=project_id, nodes=roots, confirmed=confirmed)

    def confirm_outline(self, user_id: str, project_id: str) -> OutlineTreePublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise OutlineNotFoundError()
        project.current_step = ProjectStep.WRITE.value
        ChapterService(self._db).ensure_chapters_for_project(project_id)
        self._db.commit()
        roots = build_tree(flat, self._outline.loads_score_refs)
        return OutlineTreePublic(project_id=project_id, nodes=roots, confirmed=True)

    def flatten_tree_for_save(self, nodes: list[OutlineNodePublic], parent_id: str | None = None) -> list[OutlineNodeInput]:
        out: list[OutlineNodeInput] = []
        for idx, node in enumerate(nodes):
            out.append(
                OutlineNodeInput(
                    id=node.id,
                    parent_id=parent_id,
                    title=node.title,
                    level=node.level,
                    target_words=node.target_words,
                    sort=node.sort if node.sort else idx,
                    score_refs=node.score_refs,
                )
            )
            if node.children:
                out.extend(self.flatten_tree_for_save(node.children, node.id))
        return out
