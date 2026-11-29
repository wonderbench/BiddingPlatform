"""章节撰写用例。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.errors import (
    ChapterBlockedError,
    ChapterBusyError,
    ChapterNotFoundError,
    ChapterWriteError,
)
from app.domains.chapters.lease import ChapterLeaseService
from app.domains.chapters.models import Chapter
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.chapters.schemas import (
    ChapterEditingBy,
    ChapterJobResponse,
    ChapterListPublic,
    ChapterPublic,
    ChapterRewriteRequest,
    ChapterStaleRewritePublic,
    ChapterWriteRequest,
)
from app.domains.jobs.enums import JobType
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import advance_project_step, ProjectStep
from app.domains.chapters.service_query import _parse_knowledge_hits, ChapterQueryMixin
from app.domains.chapters.service_patch import ChapterPatchMixin
from app.domains.chapters.service_assist import ChapterAssistMixin


# 事实变更后批量重写的临时要求（仅本次 Job 生效）
STALE_REWRITE_REQUIREMENT = (
    "项目事实已更新：请对照【已确认项目事实】修正本章中与之不一致的表述（项目名称、地点、工期、"
    "规模、预算等），其余内容与结构尽量保持不变。"
)


class ChapterService(ChapterQueryMixin, ChapterPatchMixin, ChapterAssistMixin):
    def __init__(self, db: Session) -> None:
        self._db = db
        self._outline = OutlineRepository(db)
        self._chapters = ChapterRepository(db)
        self._jobs = JobService(db)
        self._job_repo = JobRepository(db)

    def _assert_write_gate(self, user: User, project_id: str) -> None:
        """撰写写路径门禁：须已确认目录进入 WRITE/EXPORT；不可仅凭目录行存在绕过。"""
        project = assert_project_access(self._db, user, project_id, write=True)
        if project.current_step in (ProjectStep.WRITE.value, ProjectStep.EXPORT.value):
            return
        raise ChapterBlockedError()

    def ensure_chapters_for_project(self, project_id: str) -> None:
        flat = self._outline.list_flat(project_id)
        if not flat:
            return
        leaves = leaf_outline_nodes(flat)
        self._chapters.ensure_for_leaves(project_id, leaves)

    def _to_public(
        self,
        chapter: Chapter,
        titles: dict[str, str],
        *,
        summary: bool = False,
        editing_by: ChapterEditingBy | None = None,
    ) -> ChapterPublic:
        raw =chapter.content_md or ""
        content_chars = len("".join(raw.split()))
        return ChapterPublic(
            id=chapter.id,
            project_id=chapter.project_id,
            outline_node_id=chapter.outline_node_id,
            title=titles.get(chapter.outline_node_id, "未命名章节"),
            # 进度轮询可省略正文，避免长任务反复传输全文
            content_md="" if summary else raw,
            content_chars=content_chars,
            status=chapter.status,
            model_used=chapter.model_used,
            knowledge_hits=[] if summary else _parse_knowledge_hits(chapter.knowledge_hits_json),
            version=chapter.version,
            content_stale=bool(getattr(chapter, "content_stale", False)),
            locked_from_proposal=bool(getattr(chapter, "locked_from_proposal", False)),
            updated_at=chapter.updated_at,
            editing_by=editing_by,
        )

    def _assert_nodes_idle(self, project_id: str, target_node_ids: set[str]) -> None:
        """NODE_BUSY：目标叶子已在 generating，或未结束 write/rewrite Job 覆盖同一节点。"""
        if not target_node_ids:
            return
        chapters = self._chapters.list_by_outline_nodes(project_id, list(target_node_ids))
        if any(c.status == ChapterStatus.GENERATING.value for c in chapters):
            raise ChapterBusyError("该段正在生成中，请稍后再试")

        active = self._job_repo.list_active_for_project(
            project_id,
            [JobType.WRITE_CHAPTERS.value, JobType.REWRITE_CHAPTER.value],
        )
        canceling = False
        for job in active:
            if bool(getattr(job, "cancel_requested", False)):
                canceling = True
            try:
                payload = json.loads(job.payload_json or "{}")
            except json.JSONDecodeError:
                continue
            if job.type == JobType.WRITE_CHAPTERS.value:
                job_nodes = payload.get("node_ids")
                if isinstance(job_nodes, list) and job_nodes:
                    overlap = target_node_ids.intersection(str(x) for x in job_nodes)
                    if overlap:
                        raise ChapterBusyError(
                            "正在终止上一轮生成，请稍后再试"
                            if canceling or bool(getattr(job, "cancel_requested", False))
                            else "该段正在生成中，请稍后再试"
                        )
                else:
                    # 无 node_ids 表示整本叶子
                    raise ChapterBusyError(
                        "正在终止上一轮生成，请稍后再试"
                        if bool(getattr(job, "cancel_requested", False))
                        else "该段正在生成中，请稍后再试"
                    )
            elif job.type == JobType.REWRITE_CHAPTER.value:
                chapter_id = payload.get("chapter_id")
                if not chapter_id:
                    continue
                chapter = self._chapters.get_for_project(project_id, str(chapter_id))
                if chapter is not None and chapter.outline_node_id in target_node_ids:
                    raise ChapterBusyError(
                        "正在终止上一轮生成，请稍后再试"
                        if bool(getattr(job, "cancel_requested", False))
                        else "该段正在生成中，请稍后再试"
                    )

    def list_chapters(
        self,
        user: User,
        project_id: str,
        *,
        summary: bool = False,
    ) -> ChapterListPublic:
        # GET 只读：viewer 可读；不隐式 ensure_chapters / commit（章节由 confirm/worker 写路径创建）
        assert_project_access(self._db, user, project_id, write=False)
        flat = self._outline.list_flat(project_id)
        titles = {n.id: n.title for n in flat}
        rows = self._chapters.list_for_project(project_id)
        sort_key = {n.id: (n.sort, n.level) for n in flat}
        rows.sort(key=lambda c: sort_key.get(c.outline_node_id, (9999, 99)))
        editing = ChapterLeaseService(self._db).editing_by_others(project_id, user.id)
        return ChapterListPublic(
            project_id=project_id,
            chapters=[
                self._to_public(c, titles, summary=summary, editing_by=editing.get(c.id))
                for c in rows
            ],
            summary=summary,
        )

    def get_chapter(self, user: User, project_id: str, chapter_id: str) -> ChapterPublic:
        assert_project_access(self._db, user, project_id, write=False)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        titles = {n.id: n.title for n in self._outline.list_flat(project_id)}
        editing = ChapterLeaseService(self._db).editing_by_others(project_id, user.id)
        return self._to_public(chapter, titles, editing_by=editing.get(chapter.id))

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

        # 入口与单次生成上限对齐，避免 UI 大档进 Job 后卡 generating
        from app.integrations.llm.prompts.chapter import CHAPTER_SINGLE_REQUEST_CHAR_CAP

        over = [
            n
            for n in leaves
            if n.id in target_ids and int(n.target_words or 0) > CHAPTER_SINGLE_REQUEST_CHAR_CAP
        ]
        if over:
            sample = "、".join((n.title or "未命名")[:20] for n in over[:3])
            raise ChapterWriteError(
                f"有 {len(over)} 个章节目标字数超过单次上限 "
                f"{CHAPTER_SINGLE_REQUEST_CHAR_CAP}（如「{sample}」），"
                "请先在目录中拆分子节或调低字数档位后再生成"
            )

        job_payload: dict[str, object] = {}
        if payload.node_ids:
            job_payload["node_ids"] = payload.node_ids
        if payload.force:
            job_payload["force"] = True
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref.strip()
        from app.domains.projects.models import Project
        from app.integrations.llm.prompts import build_prompt_snapshot

        project = self._db.get(Project, project_id)
        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "chapter.write",
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        payload_json = json.dumps(job_payload, ensure_ascii=False)

        # 同 payload 未结束 Job 仍复用，避免双击误报 NODE_BUSY
        existing = self._job_repo.find_active(
            job_type=JobType.WRITE_CHAPTERS.value,
            project_id=project_id,
        )
        if existing is not None and (existing.payload_json or "{}") == payload_json:
            return ChapterJobResponse(job_id=existing.id)

        # 忙检与入队同事务：先 flush Job 再 commit，缩小双请求竞态窗
        self._assert_nodes_idle(project_id, target_ids)
        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.WRITE_CHAPTERS.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            ),
            commit=False,
        )
        self._db.commit()
        self._db.refresh(job)
        return ChapterJobResponse(job_id=job.id)

    def start_rewrite(
        self,
        user: User,
        project_id: str,
        chapter_id: str,
        payload: ChapterRewriteRequest | None = None,
    ) -> ChapterJobResponse:
        self._assert_write_gate(user, project_id)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()

        job_payload: dict[str, object] = {"chapter_id": chapter_id}
        if payload and payload.model_ref:
            job_payload["model_ref"] = payload.model_ref.strip()
        # 仅本次 Job 生效，不写入 write_meta.require
        if payload and payload.requirements:
            req = payload.requirements.strip()
            if req:
                job_payload["requirements"] = req
        from app.domains.projects.models import Project
        from app.integrations.llm.prompts import build_prompt_snapshot

        project = self._db.get(Project, project_id)
        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "chapter.rewrite",
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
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

    def start_rewrite_stale(self, user: User, project_id: str) -> ChapterStaleRewritePublic:
        """为每个 content_stale 章节入队一次重写，要求按最新已确认事实修正。"""
        self._assert_write_gate(user, project_id)
        rows = [
            c
            for c in self._chapters.list_for_project(project_id)
            if c.content_stale and (c.content_md or "").strip()
        ]
        job_ids: list[str] = []
        chapter_ids: list[str] = []
        skipped: list[str] = []
        for chapter in rows:
            try:
                resp = self.start_rewrite(
                    user,
                    project_id,
                    chapter.id,
                    ChapterRewriteRequest(requirements=STALE_REWRITE_REQUIREMENT),
                )
            except AppError as exc:
                skipped.append(f"{chapter.id}: {exc.message}")
                continue
            job_ids.append(resp.job_id)
            chapter_ids.append(chapter.id)
        return ChapterStaleRewritePublic(
            job_ids=job_ids, chapter_ids=chapter_ids, skipped=skipped
        )

    def confirm_write(self, user: User, project_id: str) -> ChapterListPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        rows = self._chapters.list_for_project(project_id)
        has_content = any((c.content_md or "").strip() for c in rows)
        if not has_content:
            raise ChapterWriteError("请至少完成一个章节的正文后再进入导出")
        project.current_step = advance_project_step(project.current_step, ProjectStep.EXPORT)
        self._db.commit()
        record_activity(
            self._db,
            action="chapters.confirm_write",
            summary="确认正文并进入导出",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="project",
            resource_id=project_id,
            project_id=project_id,
        )
        self._db.commit()
        return self.list_chapters(user, project_id)
