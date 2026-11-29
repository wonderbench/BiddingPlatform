"""章节正文保存用例：单章与批量 patch。"""

from __future__ import annotations

from hashlib import sha256

from app.domains.admin.logging import record_activity
from app.domains.auth.integration_tokens import integration_activity_detail
from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.errors import (
    ChapterBusyError,
    ChapterNotFoundError,
    ChapterWriteError,
)
from app.domains.chapters.lease import ChapterLeaseService
from app.domains.chapters.models import Chapter
from app.domains.chapters.schemas import (
    ChapterBatchPatchPublic,
    ChapterBatchPatchRequest,
    ChapterPatchRequest,
    ChapterPublic,
)


class ChapterPatchMixin:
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
        if chapter.version != payload.expected_version:
            raise ChapterLeaseService(self._db).conflict_error(chapter.id, user.id)
        # 生成中禁止人工覆盖，避免与 AI 发布竞态
        if chapter.status == ChapterStatus.GENERATING.value:
            raise ChapterBusyError()
        old_version = self._apply_chapter_patch(project_id, chapter, payload)
        self._db.commit()
        content_hash = sha256((chapter.content_md or "").encode("utf-8")).hexdigest()
        record_activity(
            self._db,
            action="chapter.patch",
            summary="保存章节草稿",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="chapter",
            resource_id=chapter.id,
            project_id=project_id,
            detail={
                **integration_activity_detail(user),
                "old_version": old_version,
                "new_version": int(chapter.version or 1),
                "content_hash": content_hash,
                "content_chars": len(chapter.content_md or ""),
            },
        )
        self._db.commit()
        flat = self._outline.list_flat(project_id)
        titles = {n.id: n.title for n in flat}
        return self._to_public(chapter, titles)

    def _apply_chapter_patch(
        self,
        project_id: str,
        chapter: Chapter,
        payload: ChapterPatchRequest,
        *,
        check_idle: bool = True,
    ) -> int:
        """写入单章字段但不提交，供单章与原子批量保存共用。"""
        old_version = int(chapter.version or 1)
        changed = False
        if payload.content_md is not None:
            if check_idle:
                self._assert_nodes_idle(project_id, {chapter.outline_node_id})
            changed = (chapter.content_md or "") != payload.content_md
            chapter.content_md = payload.content_md
            if changed:
                # 人工改过正文视为已按最新事实处理
                chapter.content_stale = False
            if payload.status is None and chapter.status in (
                ChapterStatus.EMPTY.value,
                ChapterStatus.FAILED.value,
            ):
                chapter.status = ChapterStatus.DRAFT.value
                changed = True
            from app.domains.images.refs import sync_chapter_image_refs

            sync_chapter_image_refs(self._db, chapter.id, chapter.content_md or "")
        if payload.status is not None:
            changed = changed or chapter.status != payload.status.value
            chapter.status = payload.status.value
        if changed:
            chapter.version += 1
        return old_version

    def patch_chapters_batch(
        self,
        user: User,
        project_id: str,
        payload: ChapterBatchPatchRequest,
    ) -> ChapterBatchPatchPublic:
        """原子保存多个章节：任一校验或写入失败时整批回滚。"""
        self._assert_write_gate(user, project_id)
        self.ensure_chapters_for_project(project_id)
        chapter_ids = [item.chapter_id for item in payload.changes]
        if len(set(chapter_ids)) != len(chapter_ids):
            raise ChapterWriteError("同一章节不能在一次批量保存中重复出现")

        rows = self._chapters.list_by_ids(project_id, chapter_ids)
        by_id = {row.id: row for row in rows}
        if len(by_id) != len(chapter_ids):
            raise ChapterNotFoundError()
        for item in payload.changes:
            chapter = by_id[item.chapter_id]
            if chapter.version != item.expected_version:
                raise ChapterLeaseService(self._db).conflict_error(chapter.id, user.id)
            if chapter.status == ChapterStatus.GENERATING.value:
                raise ChapterBusyError()

        content_node_ids = {
            by_id[item.chapter_id].outline_node_id
            for item in payload.changes
            if item.content_md is not None
        }
        self._assert_nodes_idle(project_id, content_node_ids)
        old_versions: dict[str, int] = {}
        try:
            for item in payload.changes:
                chapter = by_id[item.chapter_id]
                old_versions[chapter.id] = self._apply_chapter_patch(
                    project_id, chapter, item, check_idle=False
                )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

        record_activity(
            self._db,
            action="chapter.patch_batch",
            summary="批量保存章节草稿",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="project",
            resource_id=project_id,
            project_id=project_id,
            detail={
                **integration_activity_detail(user),
                "chapter_ids": chapter_ids,
                "versions": [
                    {
                        "chapter_id": chapter.id,
                        "old_version": old_versions[chapter.id],
                        "new_version": int(chapter.version or 1),
                        "content_hash": sha256(
                            (chapter.content_md or "").encode("utf-8")
                        ).hexdigest(),
                    }
                    for chapter in (by_id[item.chapter_id] for item in payload.changes)
                ],
            },
        )
        self._db.commit()
        titles = {n.id: n.title for n in self._outline.list_flat(project_id)}
        return ChapterBatchPatchPublic(
            chapters=[self._to_public(by_id[item.chapter_id], titles) for item in payload.changes]
        )
