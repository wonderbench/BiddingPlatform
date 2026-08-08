"""章节撰写用例。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.errors import (
    ChapterBlockedError,
    ChapterBusyError,
    ChapterNotFoundError,
    ChapterWriteError,
)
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
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, advance_project_step


class ChapterService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._outline = OutlineRepository(db)
        self._chapters = ChapterRepository(db)
        self._jobs = JobService(db)
        self._job_repo = JobRepository(db)

    def _assert_write_gate(self, user: User, project_id: str) -> None:
        project = assert_project_access(self._db, user, project_id, write=True)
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

    def _assert_nodes_idle(self, project_id: str, target_node_ids: set[str]) -> None:
        """NODE_BUSY：目标叶子已在 generating，或未结束 write/rewrite Job 覆盖同一节点。"""
        if not target_node_ids:
            return
        chapters = self._chapters.list_by_outline_nodes(project_id, list(target_node_ids))
        if any(c.status == ChapterStatus.GENERATING.value for c in chapters):
            raise ChapterBusyError()

        active = self._job_repo.list_active_for_project(
            project_id,
            [JobType.WRITE_CHAPTERS.value, JobType.REWRITE_CHAPTER.value],
        )
        for job in active:
            try:
                payload = json.loads(job.payload_json or "{}")
            except json.JSONDecodeError:
                continue
            if job.type == JobType.WRITE_CHAPTERS.value:
                job_nodes = payload.get("node_ids")
                if isinstance(job_nodes, list) and job_nodes:
                    overlap = target_node_ids.intersection(str(x) for x in job_nodes)
                    if overlap:
                        raise ChapterBusyError()
                else:
                    # 无 node_ids 表示整本叶子
                    raise ChapterBusyError()
            elif job.type == JobType.REWRITE_CHAPTER.value:
                chapter_id = payload.get("chapter_id")
                if not chapter_id:
                    continue
                chapter = self._chapters.get_for_project(project_id, str(chapter_id))
                if chapter is not None and chapter.outline_node_id in target_node_ids:
                    raise ChapterBusyError()

    def list_chapters(self, user: User, project_id: str) -> ChapterListPublic:
        assert_project_access(self._db, user, project_id, write=False)
        self._assert_write_gate(user, project_id)
        self.ensure_chapters_for_project(project_id)
        flat = self._outline.list_flat(project_id)
        titles = {n.id: n.title for n in flat}
        rows = self._chapters.list_for_project(project_id)
        sort_key = {n.id: (n.sort, n.level) for n in flat}
        rows.sort(key=lambda c: sort_key.get(c.outline_node_id, (9999, 99)))
        self._db.commit()
        return ChapterListPublic(
            project_id=project_id,
            chapters=[self._to_public(c, titles) for c in rows],
        )

    def patch_chapter(
        self,
        user: User,
        project_id: str,
        chapter_id: str,
        payload: ChapterPatchRequest,
    ) -> ChapterPublic:
        self._assert_write_gate(user, project_id)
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
        user: User,
        project_id: str,
        payload: ChapterWriteRequest,
    ) -> ChapterJobResponse:
        self._assert_write_gate(user, project_id)
        self.ensure_chapters_for_project(project_id)
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise ChapterWriteError("请先保存方案目录")

        leaves = leaf_outline_nodes(flat)
        if payload.node_ids:
            allowed = {n.id for n in leaves}
            target_ids = {nid for nid in payload.node_ids if nid in allowed}
        else:
            target_ids = {n.id for n in leaves}

        job_payload: dict[str, object] = {}
        if payload.node_ids:
            job_payload["node_ids"] = payload.node_ids
        if payload.force:
            job_payload["force"] = True
        payload_json = json.dumps(job_payload, ensure_ascii=False)

        # 同 payload 未结束 Job 仍复用，避免双击误报 NODE_BUSY
        existing = self._job_repo.find_active(
            job_type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
        )
        if existing is not None and (existing.payload_json or "{}") == payload_json:
            return ChapterJobResponse(job_id=existing.id)

        self._assert_nodes_idle(project_id, target_ids)

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.WRITE_CHAPTERS.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return ChapterJobResponse(job_id=job.id)

    def start_rewrite(self, user: User, project_id: str, chapter_id: str) -> ChapterJobResponse:
        self._assert_write_gate(user, project_id)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()

        job_payload = {"chapter_id": chapter_id}
        payload_json = json.dumps(job_payload, ensure_ascii=False)
        existing = self._job_repo.find_active(
            job_type=JobType.REWRITE_CHAPTER.value,
            project_id=project_id,
        )
        if existing is not None and (existing.payload_json or "{}") == payload_json:
            return ChapterJobResponse(job_id=existing.id)

        self._assert_nodes_idle(project_id, {chapter.outline_node_id})
        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.REWRITE_CHAPTER.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return ChapterJobResponse(job_id=job.id)

    def confirm_write(self, user: User, project_id: str) -> ChapterListPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        rows = self._chapters.list_for_project(project_id)
        has_content = any((c.content_md or "").strip() for c in rows)
        if not has_content:
            raise ChapterWriteError("请至少完成一个章节的正文后再进入导出")
        project.current_step = advance_project_step(project.current_step, ProjectStep.EXPORT)
        self._db.commit()
        return self.list_chapters(user, project_id)
