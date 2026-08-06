"""章节撰写用例。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.errors import ChapterBlockedError, ChapterNotFoundError, ChapterWriteError
from app.domains.chapters.models import Chapter
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.chapters.schemas import (
    ChapterJobResponse,
    ChapterListPublic,
    ChapterPatchRequest,
    ChapterPublic,
    ChapterWriteRequest,
)
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.enums import ProjectStep
from app.domains.projects.errors import ProjectNotFoundError
from app.domains.projects.repository import ProjectRepository


class ChapterService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)
        self._outline = OutlineRepository(db)
        self._chapters = ChapterRepository(db)
        self._jobs = JobService(db)

    def _assert_write_gate(self, project_id: str, user_id: str) -> None:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        if project.current_step in (ProjectStep.WRITE.value, ProjectStep.EXPORT.value):
            return
        if self._outline.list_flat(project_id):
            return
        raise ChapterBlockedError()

    def ensure_chapters_for_project(self, project_id: str) -> None:
        flat = self._outline.list_flat(project_id)
        if not flat:
            return
        leaves = leaf_outline_nodes(flat)
        self._chapters.ensure_for_leaves(project_id, leaves)

    def _to_public(self, chapter: Chapter, titles: dict[str, str]) -> ChapterPublic:
        return ChapterPublic(
            id=chapter.id,
            project_id=chapter.project_id,
            outline_node_id=chapter.outline_node_id,
            title=titles.get(chapter.outline_node_id, "未命名章节"),
            content_md=chapter.content_md,
            status=chapter.status,
            model_used=chapter.model_used,
            version=chapter.version,
            updated_at=chapter.updated_at,
        )

    def list_chapters(self, user_id: str, project_id: str) -> ChapterListPublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        self._assert_write_gate(project_id, user_id)
        self.ensure_chapters_for_project(project_id)
        flat = self._outline.list_flat(project_id)
        titles = {n.id: n.title for n in flat}
        rows = self._chapters.list_for_project(project_id)
        # 按目录 sort 排序
        sort_key = {n.id: (n.sort, n.level) for n in flat}
        rows.sort(key=lambda c: sort_key.get(c.outline_node_id, (9999, 99)))
        self._db.commit()
        return ChapterListPublic(
            project_id=project_id,
            chapters=[self._to_public(c, titles) for c in rows],
        )

    def patch_chapter(
        self,
        user_id: str,
        project_id: str,
        chapter_id: str,
        payload: ChapterPatchRequest,
    ) -> ChapterPublic:
        self._assert_write_gate(project_id, user_id)
        self.ensure_chapters_for_project(project_id)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        if payload.content_md is not None:
            chapter.content_md = payload.content_md
            chapter.version += 1
            if payload.status is None and chapter.status in (
                ChapterStatus.EMPTY.value,
                ChapterStatus.FAILED.value,
            ):
                chapter.status = ChapterStatus.DRAFT.value
        if payload.status is not None:
            chapter.status = payload.status
        self._db.commit()
        flat = self._outline.list_flat(project_id)
        titles = {n.id: n.title for n in flat}
        return self._to_public(chapter, titles)

    def start_write(
        self,
        user_id: str,
        project_id: str,
        payload: ChapterWriteRequest,
    ) -> ChapterJobResponse:
        self._assert_write_gate(project_id, user_id)
        self.ensure_chapters_for_project(project_id)
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise ChapterWriteError("请先保存方案目录")

        job_payload: dict[str, object] = {}
        if payload.node_ids:
            job_payload["node_ids"] = payload.node_ids

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.WRITE_CHAPTERS.value,
                project_id=project_id,
                user_id=user_id,
                payload=job_payload,
            )
        )
        return ChapterJobResponse(job_id=job.id)

    def start_rewrite(self, user_id: str, project_id: str, chapter_id: str) -> ChapterJobResponse:
        self._assert_write_gate(project_id, user_id)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.REWRITE_CHAPTER.value,
                project_id=project_id,
                user_id=user_id,
                payload={"chapter_id": chapter_id},
            )
        )
        return ChapterJobResponse(job_id=job.id)

    def confirm_write(self, user_id: str, project_id: str) -> ChapterListPublic:
        project = self._projects.get_by_id_for_user(project_id, user_id)
        if project is None:
            raise ProjectNotFoundError()
        rows = self._chapters.list_for_project(project_id)
        has_content = any((c.content_md or "").strip() for c in rows)
        if not has_content:
            raise ChapterWriteError("请至少完成一个章节的正文后再进入导出")
        project.current_step = ProjectStep.EXPORT.value
        self._db.commit()
        return self.list_chapters(user_id, project_id)
