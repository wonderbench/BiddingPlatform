"""章节撰写用例。"""

from __future__ import annotations

import json
from hashlib import sha256

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.admin.logging import record_activity, record_usage
from app.domains.auth.models import User
from app.domains.auth.integration_tokens import integration_activity_detail
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.errors import (
    ChapterBlockedError,
    ChapterBusyError,
    ChapterNotFoundError,
    ChapterVersionConflictError,
    ChapterWriteError,
)
from app.domains.chapters.handlers import (
    _chapter_score_prompt_section,
    _effective_score_refs,
    _l1_outline_node,
    _load_l1_direction_content,
    _load_plan_md,
    _plan_excerpt,
    _slice_plan_for_chapter,
)
from app.domains.chapters.models import Chapter, ChapterKnowledgeEvidence
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.chapters.image_keywords import (
    build_image_keywords_rendered,
    parse_image_keywords,
)
from app.domains.chapters.schemas import (
    ChapterBatchPatchPublic,
    ChapterBatchPatchRequest,
    ChapterJobResponse,
    ChapterListPublic,
    ChapterPatchRequest,
    ChapterPublic,
    ChapterRewriteRequest,
    ChapterStaleRewritePublic,
    ChapterWriteRequest,
    ImageKeywordsRequest,
    ImageKeywordsResponse,
    TextTransformRequest,
    TextTransformResponse,
    TerminologyCheckPublic,
    TerminologyCheckRequest,
    TerminologyFindingPublic,
    WriteAssistRequest,
    WriteAssistResponse,
)
from app.domains.knowledge.enums import KnowledgeRetrievalMode
from app.domains.knowledge.models import KnowledgeItem
from app.domains.knowledge.schemas import (
    KnowledgeEvidenceListPublic,
    KnowledgeEvidencePublic,
)
from app.domains.chapters.text_transform import (
    build_text_transform_rendered,
    cap_transform_text,
)
from app.domains.chapters.write_assist import build_write_assist_rendered, cap_assist_text
from app.domains.jobs.enums import JobType
from app.domains.jobs.repository import JobRepository
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.knowledge.schemas import KnowledgeHitRef
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, advance_project_step
from app.domains.projects.enums import EngineeringIndustry, industry_needs_confirmation
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.domains.chapters.terminology import DEFAULT_TERMINOLOGY_PACK, scan_text


def _parse_knowledge_hits(raw: str | None) -> list[KnowledgeHitRef]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out: list[KnowledgeHitRef] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        kid = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        if kid and title:
            out.append(KnowledgeHitRef(id=kid, title=title))
    return out



# 事实变更后批量重写的临时要求（仅本次 Job 生效）
STALE_REWRITE_REQUIREMENT = (
    "项目事实已更新：请对照【已确认项目事实】修正本章中与之不一致的表述（项目名称、地点、工期、"
    "规模、预算等），其余内容与结构尽量保持不变。"
)

class ChapterService:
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
    ) -> ChapterPublic:
        raw = chapter.content_md or ""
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
        return ChapterListPublic(
            project_id=project_id,
            chapters=[self._to_public(c, titles, summary=summary) for c in rows],
            summary=summary,
        )

    def get_chapter(self, user: User, project_id: str, chapter_id: str) -> ChapterPublic:
        assert_project_access(self._db, user, project_id, write=False)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        titles = {n.id: n.title for n in self._outline.list_flat(project_id)}
        return self._to_public(chapter, titles)

    def terminology_check(
        self,
        user: User,
        project_id: str,
        payload: TerminologyCheckRequest,
    ) -> TerminologyCheckPublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        applicable = not industry_needs_confirmation(project.biz_type) and project.biz_type != EngineeringIndustry.OTHER.value
        enabled = bool(DEFAULT_TERMINOLOGY_PACK.rules)
        rows = self._chapters.list_for_project(project_id)
        if payload.chapter_id:
            rows = [row for row in rows if row.id == payload.chapter_id]
            if not rows:
                raise ChapterNotFoundError()
        titles = {node.id: node.title for node in self._outline.list_flat(project_id)}
        findings: list[TerminologyFindingPublic] = []
        scanned_chars = 0
        if applicable and enabled:
            for chapter in rows:
                content = chapter.content_md or ""
                scanned_chars += len(content)
                for item in scan_text(content, DEFAULT_TERMINOLOGY_PACK):
                    findings.append(
                        TerminologyFindingPublic(
                            **item,
                            chapter_id=chapter.id,
                            outline_node_id=chapter.outline_node_id,
                            chapter_title=titles.get(chapter.outline_node_id, "未命名章节"),
                            chapter_version=int(chapter.version or 1),
                        )
                    )
        result = TerminologyCheckPublic(
            project_id=project_id,
            applicable=applicable,
            enabled=enabled,
            pack_id=DEFAULT_TERMINOLOGY_PACK.pack_id,
            pack_version=DEFAULT_TERMINOLOGY_PACK.version,
            scanned_chapter_count=len(rows) if applicable else 0,
            scanned_chars=scanned_chars,
            hit_count=len(findings),
            items=findings,
        )
        record_activity(
            self._db,
            action="chapter.terminology_check",
            summary="检查正文术语",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="chapter",
            resource_id=payload.chapter_id,
            project_id=project_id,
            detail={
                "scope": "chapter" if payload.chapter_id else "project",
                "applicable": applicable,
                "enabled": enabled,
                "pack_version": DEFAULT_TERMINOLOGY_PACK.version,
                "chapter_versions": {row.id: int(row.version or 1) for row in rows},
                "scanned_chars": scanned_chars,
                "hit_count": len(findings),
            },
        )
        self._db.commit()
        return result

    def list_knowledge_evidence(
        self,
        user: User,
        project_id: str,
        chapter_id: str,
    ) -> KnowledgeEvidenceListPublic:
        """返回当前章节版本对应的知识注入证据（只读）。"""
        from sqlalchemy import select

        assert_project_access(self._db, user, project_id, write=False)
        chapter = self._chapters.get_for_project(project_id, chapter_id)
        if chapter is None:
            raise ChapterNotFoundError()
        rows = list(
            self._db.scalars(
                select(ChapterKnowledgeEvidence)
                .where(
                    ChapterKnowledgeEvidence.chapter_id == chapter.id,
                    ChapterKnowledgeEvidence.chapter_version == int(chapter.version or 1),
                )
                .order_by(ChapterKnowledgeEvidence.prompt_order.asc())
            )
        )
        # 对比当前资料 content_hash，标记过期
        item_ids = [r.knowledge_item_id for r in rows if r.knowledge_item_id]
        current_hashes: dict[str, str | None] = {}
        if item_ids:
            for item in self._db.scalars(
                select(KnowledgeItem).where(KnowledgeItem.id.in_(item_ids))
            ):
                current_hashes[item.id] = item.content_hash
        items: list[KnowledgeEvidencePublic] = []
        for row in rows:
            try:
                mode = KnowledgeRetrievalMode(row.retrieval_mode)
            except ValueError:
                mode = KnowledgeRetrievalMode.LEGACY_UNVERIFIABLE
            cur_hash = (
                current_hashes.get(row.knowledge_item_id)
                if row.knowledge_item_id
                else None
            )
            stale = bool(
                row.item_content_hash
                and cur_hash is not None
                and cur_hash != row.item_content_hash
            )
            items.append(
                KnowledgeEvidencePublic(
                    id=row.id,
                    chapter_id=row.chapter_id,
                    job_id=row.job_id,
                    chapter_version=row.chapter_version,
                    knowledge_item_id=row.knowledge_item_id,
                    knowledge_title_snapshot=row.knowledge_title_snapshot,
                    chunk_id=row.chunk_id,
                    heading_path=row.heading_path or "",
                    retrieval_mode=mode,
                    item_content_hash=row.item_content_hash,
                    excerpt_text=row.excerpt_text,
                    excerpt_hash=row.excerpt_hash,
                    prompt_order=row.prompt_order,
                    retriever_version=row.retriever_version,
                    knowledge_revision=row.knowledge_revision,
                    created_at=row.created_at,
                    stale=stale,
                )
            )
        # 旧稿仅有 knowledge_hits、无证据行：回退展示 legacy_unverifiable
        if not items:
            for order, hit in enumerate(
                _parse_knowledge_hits(chapter.knowledge_hits_json),
                start=1,
            ):
                items.append(
                    KnowledgeEvidencePublic(
                        id=f"legacy:{chapter.id}:{hit.id}:{order}",
                        chapter_id=chapter.id,
                        job_id=None,
                        chapter_version=int(chapter.version or 1),
                        knowledge_item_id=hit.id,
                        knowledge_title_snapshot=hit.title,
                        chunk_id=None,
                        heading_path="",
                        retrieval_mode=KnowledgeRetrievalMode.LEGACY_UNVERIFIABLE,
                        item_content_hash=None,
                        excerpt_text="（历史版本仅记录资料标题，无可核验摘录）",
                        excerpt_hash="",
                        prompt_order=order,
                        retriever_version="legacy",
                        knowledge_revision=None,
                        created_at=chapter.updated_at,
                        stale=False,
                    )
                )
        return KnowledgeEvidenceListPublic(
            items=items,
            unused_reason=chapter.knowledge_unused_reason,
            chapter_version=int(chapter.version or 1),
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
        if chapter.version != payload.expected_version:
            raise ChapterVersionConflictError()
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
                raise ChapterVersionConflictError()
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

    @staticmethod
    def _node_path_titles(node: OutlineNode, by_id: dict[str, OutlineNode]) -> str:
        parts: list[str] = []
        cur: OutlineNode | None = node
        guard = 0
        while cur is not None and guard < 16:
            parts.append(cur.title)
            cur = by_id.get(cur.parent_id) if cur.parent_id else None
            guard += 1
        parts.reverse()
        return " / ".join(parts)

    def write_assist(
        self,
        user: User,
        project_id: str,
        payload: WriteAssistRequest,
    ) -> WriteAssistResponse:
        """同步 AI 帮写：填段落设置中的方向/要求，非 Job。"""
        self._assert_write_gate(user, project_id)
        flat = self._outline.list_flat(project_id)
        by_id = {n.id: n for n in flat}
        node = by_id.get(payload.outline_node_id)
        if node is None:
            raise ChapterWriteError("目录节点不存在")

        score_refs = _effective_score_refs(node, by_id)
        score_section = _chapter_score_prompt_section(self._db, project_id, score_refs)
        # 帮写只需轻量评分摘录，去掉章节提示标题
        score_snippet = score_section.replace("## 本章须响应的评分点\n", "").strip()
        if len(score_snippet) > 600:
            score_snippet = score_snippet[:600] + "…"

        defaults = SettingsAiRepository(self._db).get_defaults(user.id)
        default_ref = None
        if defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        try:
            resolved = resolve_llm_for_user(
                self._db,
                user.id,
                model_ref=None,
                default_ref=default_ref,
            )
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc

        from app.domains.plan.chapter_context import (
            ChapterQuery,
            assemble_chapter_context,
            format_chapter_context_compact,
            role_from_project_biz,
        )
        from app.domains.projects.models import Project

        project = self._db.get(Project, project_id)
        path = self._node_path_titles(node, by_id)
        plan_src = _load_plan_md(self._db, project_id)
        biz_role = None
        if project is not None:
            biz_role = role_from_project_biz(
                getattr(project, "biz_type", None),
                getattr(project, "biz_subtype", None),
            )
        l1 = _l1_outline_node(node, by_id)
        chapter_key = None
        l1_direction = ""
        if l1 is not None:
            chapter_key = (getattr(l1, "chapter_key", None) or "").strip() or None
            l1_direction = _load_l1_direction_content(
                self._db,
                project_id,
                l1.title or "",
                chapter_key=chapter_key,
            )
        path_parts = [p.strip() for p in path.split(" / ") if p.strip()]
        ancestor_titles = (
            tuple(path_parts[:-1])
            if path_parts and path_parts[-1] == (node.title or "").strip()
            else tuple(path_parts)
        )
        ctx_pack = assemble_chapter_context(
            self._db,
            ChapterQuery(
                project_id=project_id,
                chapter_key=chapter_key,
                outline_node_id=node.id,
                title=node.title or "",
                ancestor_titles=ancestor_titles,
                l1_direction_md=l1_direction,
                effective_score_refs=tuple(score_refs or ()),
                project_role=biz_role,
                biz_type=getattr(project, "biz_type", None) if project else None,
                biz_subtype=getattr(project, "biz_subtype", None) if project else None,
                biz_detail=getattr(project, "biz_detail", None) if project else None,
            ),
            plan_text=plan_src,
            nodes_map=by_id,
        )
        pack_plan = str(ctx_pack.get("plan_section") or "").strip()
        if pack_plan:
            plan_excerpt = pack_plan
        else:
            plan_excerpt = _slice_plan_for_chapter(plan_src, node.title or "", path)
        eng_compact = format_chapter_context_compact(
            ctx_pack, include_plan_section=False, include_l1_direction=False
        )
        eng_blocks: list[str] = []
        if eng_compact:
            eng_blocks.append(f"【本章工程上下文】\n{eng_compact}")
        if l1_direction:
            clipped = l1_direction if len(l1_direction) <= 800 else l1_direction[:800] + "…"
            eng_blocks.append(f"【一级章编写方向】\n{clipped}")
        if eng_blocks:
            eng_prefix = "\n\n".join(eng_blocks)
            plan_excerpt = f"{eng_prefix}\n\n{plan_excerpt}" if plan_excerpt else eng_prefix
        rendered = build_write_assist_rendered(
            field=payload.field,
            node_title=node.title or "未命名",
            path_titles=path,
            plan_excerpt=plan_excerpt,
            score_snippet=score_snippet,
            hint=payload.hint,
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        try:
            llm_out = openai_compat.chat(
                messages=list(rendered.messages),
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                max_tokens=rendered.max_tokens,
                temperature=rendered.temperature,
                timeout_sec=30.0,
            )
        except LlmError as exc:
            record_usage(
                self._db,
                user_id=user.id,
                username=user.username,
                project_id=project_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation=f"write_assist_{payload.field}",
                status="failed",
                error_code="llm_error",
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                requested_max_tokens=rendered.max_tokens,
                industry_profile=rendered.industry_profile_version,
            )
            self._db.commit()
            raise ChapterWriteError(exc.message) from exc

        if (llm_out.finish_reason or "").strip().lower() == "length":
            raise ChapterWriteError("模型输出被截断，请缩短提示后重试")

        record_usage(
            self._db,
            user_id=user.id,
            username=user.username,
            project_id=project_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=f"write_assist_{payload.field}",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            status="succeeded",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(llm_out.content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            industry_profile=rendered.industry_profile_version,
        )
        self._db.commit()
        text = cap_assist_text(payload.field, llm_out.content)
        if not text:
            raise ChapterWriteError("模型未返回可用文本，请重试或手动填写")
        return WriteAssistResponse(text=text)

    def text_transform(
        self,
        user: User,
        project_id: str,
        payload: TextTransformRequest,
    ) -> TextTransformResponse:
        """同步选区变换：扩写/缩写/改写/总结表，非 Job。"""
        self._assert_write_gate(user, project_id)
        flat = self._outline.list_flat(project_id)
        by_id = {n.id: n for n in flat}
        node = by_id.get(payload.outline_node_id)
        if node is None:
            raise ChapterWriteError("目录节点不存在")

        defaults = SettingsAiRepository(self._db).get_defaults(user.id)
        default_ref = None
        if defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        try:
            resolved = resolve_llm_for_user(
                self._db,
                user.id,
                model_ref=None,
                default_ref=default_ref,
            )
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc

        from app.domains.projects.models import Project

        project = self._db.get(Project, project_id)
        path = self._node_path_titles(node, by_id)
        rendered = build_text_transform_rendered(
            action=payload.action,
            node_title=node.title or "未命名",
            path_titles=path,
            plan_excerpt=_plan_excerpt(self._db, project_id),
            selected_text=payload.selected_text,
            hint=payload.hint,
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        try:
            llm_out = openai_compat.chat(
                messages=list(rendered.messages),
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                max_tokens=rendered.max_tokens,
                temperature=rendered.temperature,
                timeout_sec=30.0,
            )
        except LlmError as exc:
            record_usage(
                self._db,
                user_id=user.id,
                username=user.username,
                project_id=project_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation=f"text_transform_{payload.action}",
                status="failed",
                error_code="llm_error",
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                requested_max_tokens=rendered.max_tokens,
                industry_profile=rendered.industry_profile_version,
            )
            self._db.commit()
            raise ChapterWriteError(exc.message) from exc

        if (llm_out.finish_reason or "").strip().lower() == "length":
            raise ChapterWriteError("模型输出被截断，请缩小选区后重试")

        record_usage(
            self._db,
            user_id=user.id,
            username=user.username,
            project_id=project_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=f"text_transform_{payload.action}",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            status="succeeded",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(llm_out.content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            industry_profile=rendered.industry_profile_version,
        )
        self._db.commit()
        text = cap_transform_text(payload.action, llm_out.content)
        if not text:
            raise ChapterWriteError("模型未返回可用文本，请重试或手动编辑")
        return TextTransformResponse(text=text)

    def image_keywords(
        self,
        user: User,
        project_id: str,
        payload: ImageKeywordsRequest,
    ) -> ImageKeywordsResponse:
        """同步生成插图检索关键词（非 Job），供 Step4 图库面板使用。"""
        self._assert_write_gate(user, project_id)
        flat = self._outline.list_flat(project_id)
        by_id = {n.id: n for n in flat}
        node = by_id.get(payload.outline_node_id)
        if node is None:
            raise ChapterWriteError("目录节点不存在")

        excerpt = (payload.content_excerpt or "").strip()
        if not excerpt:
            chapter = self._chapters.get_by_outline_node(project_id, node.id)
            if chapter and (chapter.content_md or "").strip():
                excerpt = chapter.content_md.strip()

        defaults = SettingsAiRepository(self._db).get_defaults(user.id)
        default_ref = None
        if defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        try:
            resolved = resolve_llm_for_user(
                self._db,
                user.id,
                model_ref=None,
                default_ref=default_ref,
            )
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc

        rendered = build_image_keywords_rendered(
            node_title=node.title or "未命名",
            path_titles=self._node_path_titles(node, by_id),
            content_excerpt=excerpt,
        )
        try:
            from app.integrations.llm.structured_chat import chat_structured

            # 插图关键词为 JSON 对象；正文撰写等自由文本仍走 openai_compat
            llm_out = chat_structured(
                messages=list(rendered.messages),
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                max_tokens=rendered.max_tokens,
                temperature=rendered.temperature,
                timeout_sec=30.0,
                want_json=True,
                disable_thinking=True,
            )
        except LlmError as exc:
            record_usage(
                self._db,
                user_id=user.id,
                username=user.username,
                project_id=project_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="image_keywords",
                status="failed",
                error_code="llm_error",
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                requested_max_tokens=rendered.max_tokens,
            )
            self._db.commit()
            raise ChapterWriteError(exc.message) from exc

        record_usage(
            self._db,
            user_id=user.id,
            username=user.username,
            project_id=project_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="image_keywords",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            status="succeeded",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(llm_out.content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
        )
        self._db.commit()
        try:
            keywords = parse_image_keywords(llm_out.content)
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc
        if not keywords:
            raise ChapterWriteError("模型未返回可用关键词，请重试")
        return ImageKeywordsResponse(keywords=keywords)
