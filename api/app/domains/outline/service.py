"""方案目录用例。"""

from __future__ import annotations

import json
from hashlib import sha256
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.auth.integration_tokens import integration_activity_detail
from app.domains.admin.logging import record_activity
from app.domains.chapters.service import ChapterService
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.chapter_titles import resolve_outline_chapter_titles
from app.domains.outline.errors import (
    OutlineBusyError,
    OutlineVersionConflictError,
    OutlineDirectionNotFoundError,
    OutlineGenerateError,
    OutlineNotFoundError,
    OutlinePreviewInvalidError,
)
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.schemas import (
    OutlineAiDiffRequest,
    OutlineAiExpandRequest,
    OutlineAiOptimizeRequest,
    OutlineConfirmRequest,
    OutlineConfirmResponse,
    OutlineDirectionApplyPreviewRequest,
    OutlineDirectionApplyPreviewResponse,
    OutlineDirectionListPublic,
    OutlineDirectionPreviewRequest,
    OutlineDirectionPublic,
    OutlineDirectionRegenerateRequest,
    OutlineDirectionUpdateRequest,
    OutlineGenerateRequest,
    OutlineGenerateResponse,
    OutlineNodeInput,
    OutlineNodePublic,
    OutlinePipelineRequest,
    OutlineReplaceRequest,
    OutlineTreePublic,
)
from app.domains.outline.tree import build_tree, nodes_from_preview_subtree
from app.domains.outline.write_lock import (
    acquire_outline_write_lock,
    human_outline_write,
)
from app.domains.outline.word_length import (
    DEFAULT_SEGMENT_WORDS,
    apply_target_words,
    leaf_nodes,
)
from app.domains.parse.models import ParseResult
from app.domains.plan.models import WritingPlan
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, advance_project_step
from app.domains.projects.models import Project


def _validate_outline_parent_refs(nodes: list[OutlineNode]) -> None:
    """拒绝自引用与环，避免 build_tree 排序无限递归。"""
    by_id = {n.id: n for n in nodes}
    for node in nodes:
        parent_id = node.parent_id
        if not parent_id:
            continue
        if parent_id == node.id:
            raise OutlineGenerateError("目录节点不能以自身为父节点")
        if parent_id not in by_id:
            raise OutlineGenerateError("目录父节点必须属于本次提交的节点集")
        seen = {node.id}
        cur = parent_id
        while cur:
            if cur in seen:
                raise OutlineGenerateError("目录父子关系存在环")
            seen.add(cur)
            parent = by_id.get(cur)
            if parent is None:
                break
            cur = parent.parent_id


def _direction_public(row: OutlineDirection) -> OutlineDirectionPublic:
    return OutlineDirectionPublic(
        id=row.id,
        sort=row.sort,
        title=row.title,
        content_md=row.content_md or "",
        catalog_style=row.catalog_style,
        catalog_level=row.catalog_level,
        extra_require=row.extra_require,
        preview_json=row.preview_json,
        chapter_key=getattr(row, "chapter_key", None),
    )


class OutlineService:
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

    def list_directions(self, user: User, project_id: str) -> OutlineDirectionListPublic:
        assert_project_access(self._db, user, project_id, write=False)
        rows = self._outline.list_directions(project_id)
        return OutlineDirectionListPublic(
            project_id=project_id,
            items=[_direction_public(r) for r in rows],
        )

    def update_direction(
        self,
        user: User,
        project_id: str,
        direction_id: str,
        payload: OutlineDirectionUpdateRequest,
    ) -> OutlineDirectionPublic:
        assert_project_access(self._db, user, project_id, write=True)
        with human_outline_write(self._db, project_id, user.id):
            row = self._outline.get_direction(project_id, direction_id)
            if row is None:
                raise OutlineDirectionNotFoundError()
            if payload.title is not None:
                row.title = payload.title.strip()
            if payload.content_md is not None:
                row.content_md = payload.content_md
            if payload.sort is not None:
                row.sort = payload.sort
            if payload.catalog_style is not None:
                row.catalog_style = payload.catalog_style.strip() or None
            if payload.catalog_level is not None:
                row.catalog_level = payload.catalog_level
            if payload.extra_require is not None:
                row.extra_require = payload.extra_require.strip() or None
            self._db.flush()
            return _direction_public(row)

    def delete_direction(
        self,
        user: User,
        project_id: str,
        direction_id: str,
    ) -> OutlineDirectionListPublic:
        assert_project_access(self._db, user, project_id, write=True)
        with human_outline_write(self._db, project_id, user.id):
            if not self._outline.delete_direction(project_id, direction_id):
                raise OutlineDirectionNotFoundError()
            self._db.flush()
            rows = self._outline.list_directions(project_id)
            return OutlineDirectionListPublic(
                project_id=project_id,
                items=[_direction_public(r) for r in rows],
            )

    def regenerate_direction(
        self,
        user: User,
        project_id: str,
        direction_id: str,
        payload: OutlineDirectionRegenerateRequest,
    ) -> OutlineGenerateResponse:
        assert_project_access(self._db, user, project_id, write=True)
        if self._outline.get_direction(project_id, direction_id) is None:
            raise OutlineDirectionNotFoundError()
        job_payload: dict = {"direction_id": direction_id}
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.GEN_OUTLINE_DIRECTION_ONE.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def preview_direction_chapter(
        self,
        user: User,
        project_id: str,
        direction_id: str,
        payload: OutlineDirectionPreviewRequest,
    ) -> OutlineGenerateResponse:
        assert_project_access(self._db, user, project_id, write=True)
        row = self._outline.get_direction(project_id, direction_id)
        if row is None:
            raise OutlineDirectionNotFoundError()
        job_payload: dict = {"direction_id": direction_id}
        if payload.catalog_style is not None:
            job_payload["catalog_style"] = payload.catalog_style
        if payload.catalog_level is not None:
            job_payload["catalog_level"] = payload.catalog_level
        if payload.extra_require is not None:
            job_payload["extra_require"] = payload.extra_require
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.GEN_OUTLINE_CHAPTER_PREVIEW.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def apply_direction_preview(
        self,
        user: User,
        project_id: str,
        direction_id: str,
        payload: OutlineDirectionApplyPreviewRequest,
    ) -> OutlineDirectionApplyPreviewResponse:
        project = assert_project_access(self._db, user, project_id, write=True)
        with human_outline_write(self._db, project_id, user.id):
            return self._apply_direction_preview_body(
                project, project_id, direction_id, payload
            )

    def _apply_direction_preview_body(
        self,
        project,
        project_id: str,
        direction_id: str,
        payload: OutlineDirectionApplyPreviewRequest,
    ) -> OutlineDirectionApplyPreviewResponse:
        row = self._outline.get_direction(project_id, direction_id)
        if row is None:
            raise OutlineDirectionNotFoundError()

        if payload.title is not None:
            row.title = payload.title.strip()
        if payload.content_md is not None:
            row.content_md = payload.content_md
        if payload.catalog_style is not None:
            row.catalog_style = payload.catalog_style.strip() or None
        if payload.catalog_level is not None:
            row.catalog_level = payload.catalog_level
        if payload.extra_require is not None:
            row.extra_require = payload.extra_require.strip() or None

        if not row.preview_json:
            raise OutlinePreviewInvalidError()

        try:
            raw = json.loads(row.preview_json)
        except json.JSONDecodeError:
            raise OutlinePreviewInvalidError("章目录预览 JSON 解析失败")
        if not isinstance(raw, list) or not raw:
            raise OutlinePreviewInvalidError()

        flat = self._outline.list_flat(project_id)
        l1_nodes = sorted([n for n in flat if n.level == 1], key=lambda n: n.sort)

        # 优先 chapter_key 定位 L1；旧数据才标题兜底并回填 key；禁止 sort 下标主路径
        root: OutlineNode | None = None
        row_key = (getattr(row, "chapter_key", None) or "").strip()
        if row_key:
            for n in l1_nodes:
                if (getattr(n, "chapter_key", None) or "").strip() == row_key:
                    root = n
                    break
        if root is None:
            for n in l1_nodes:
                if n.title.strip() == row.title.strip():
                    root = n
                    break
            if root is not None and row_key:
                root.chapter_key = row_key
            elif root is not None and not row_key:
                # 双方均无 key：分配并回填，后续不再靠标题
                new_key = str(uuid4())
                row.chapter_key = new_key
                root.chapter_key = new_key

        if root is None:
            max_sort = max((n.sort for n in l1_nodes), default=-1)
            if not row_key:
                row_key = str(uuid4())
                row.chapter_key = row_key
            root = OutlineNode(
                id=str(uuid4()),
                project_id=project_id,
                parent_id=None,
                title=row.title.strip(),
                level=1,
                target_words=0,
                sort=row.sort if row.sort >= 0 else max_sort + 1,
                chapter_key=row_key,
            )
            self._outline.add_nodes([root])
        else:
            root.title = row.title.strip()
            if row_key and not (getattr(root, "chapter_key", None) or "").strip():
                root.chapter_key = row_key
            self._outline.delete_descendants_of(project_id, root.id)

        new_nodes = nodes_from_preview_subtree(
            project_id,
            root.id,
            root.title,
            raw,
            self._outline.dumps_score_refs,
        )
        if new_nodes:
            self._outline.add_nodes(new_nodes)

        if project.current_step in (
            ProjectStep.DRAFT.value,
            ProjectStep.EXTRACT.value,
            ProjectStep.PLAN.value,
        ):
            project.current_step = ProjectStep.OUTLINE.value

        self._db.flush()
        return OutlineDirectionApplyPreviewResponse(
            direction=_direction_public(row),
            outline=self._tree_public(project_id, project),
        )

    def generate_directions(
        self,
        user: User,
        project_id: str,
        payload: OutlineGenerateRequest,
    ) -> OutlineGenerateResponse:
        project = assert_project_access(self._db, user, project_id, write=True)
        titles = resolve_outline_chapter_titles(self._db, project_id)
        if not titles:
            raise OutlineGenerateError("无法解析章名，请先配置目录分章或完成解析")

        self._ensure_outline_replace_idle(project_id)

        # 正式方向保留至 Job 成功发布；章名仅入 payload 供 handler 建草稿
        if project.current_step in (
            ProjectStep.DRAFT.value,
            ProjectStep.EXTRACT.value,
            ProjectStep.PLAN.value,
        ):
            project.current_step = ProjectStep.OUTLINE.value

        job_payload: dict = {"chapter_titles": titles}
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref
        from app.integrations.llm.prompts import build_prompt_snapshot

        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "outline.directions",
            biz_type=getattr(project, "biz_type", None),
            biz_subtype=getattr(project, "biz_subtype", None),
            biz_detail=getattr(project, "biz_detail", None),
        )
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.GEN_OUTLINE_DIRECTIONS.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return OutlineGenerateResponse(job_id=job.id)

    def generate_pipeline(
        self,
        user: User,
        project_id: str,
        payload: OutlinePipelineRequest,
    ) -> OutlineGenerateResponse:
        """投递 directions→tree 流水线 Job；不预清空正式编写方向。"""
        project = assert_project_access(self._db, user, project_id, write=True)
        titles = resolve_outline_chapter_titles(self._db, project_id)
        if not titles:
            raise OutlineGenerateError("无法解析章名，请先配置目录分章或完成解析")

        self._ensure_outline_replace_idle(project_id)

        if project.current_step in (
            ProjectStep.DRAFT.value,
            ProjectStep.EXTRACT.value,
            ProjectStep.PLAN.value,
        ):
            project.current_step = ProjectStep.OUTLINE.value

        from app.integrations.llm.prompts import build_prompt_snapshot

        job_payload: dict = {
            "include_alloc": bool(payload.include_alloc),
            "chapter_titles": titles,
            "prompt_snapshot": build_prompt_snapshot(
                "outline.generate",
                biz_type=getattr(project, "biz_type", None),
                biz_subtype=getattr(project, "biz_subtype", None),
                biz_detail=getattr(project, "biz_detail", None),
            ),
            "directions_prompt_snapshot": build_prompt_snapshot(
                "outline.directions",
                biz_type=getattr(project, "biz_type", None),
                biz_subtype=getattr(project, "biz_subtype", None),
                biz_detail=getattr(project, "biz_detail", None),
            ),
        }
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref
        job = self._enqueue_mutating_job(
            JobCreateInput(
                type=JobType.GEN_OUTLINE_PIPELINE.value,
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
        from app.domains.projects.models import Project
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
        from app.domains.projects.models import Project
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
        from app.domains.projects.models import Project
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

    def get_outline(self, user: User, project_id: str) -> OutlineTreePublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise OutlineNotFoundError()
        roots = build_tree(flat, self._outline.loads_score_refs)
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

    def replace_outline(
        self,
        user: User,
        project_id: str,
        payload: OutlineReplaceRequest,
    ) -> OutlineTreePublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        with human_outline_write(self._db, project_id, user.id):
            return self._replace_outline_body(user, project, project_id, payload)

    def _replace_outline_body(
        self,
        user: User,
        project,
        project_id: str,
        payload: OutlineReplaceRequest,
    ) -> OutlineTreePublic:
        # 生成中禁止整树覆盖，避免多标签与 AI 发布竞态
        from app.domains.jobs.repository import JobRepository
        from app.domains.outline.constants import OUTLINE_REPLACE_BUSY_JOB_TYPES

        busy = JobRepository(self._db).list_active_for_project(
            project_id,
            OUTLINE_REPLACE_BUSY_JOB_TYPES,
        )
        if busy:
            raise OutlineBusyError()
        if int(getattr(project, "outline_revision", 1) or 1) != payload.expected_revision:
            raise OutlineVersionConflictError()

        old_revision = int(getattr(project, "outline_revision", 1) or 1)

        from app.domains.knowledge.policy import strip_write_meta_knowledge_ids

        resolved_nodes: list[OutlineNode] = []
        for idx, item in enumerate(payload.nodes):
            # 整树保存忽略树内 write_meta.knowledge_ids，避免覆盖策略表；保留库内已有 knowledge_ids 兼容展示
            meta_for_store = strip_write_meta_knowledge_ids(item.write_meta)
            existing = self._outline.get_node(project_id, item.id) if item.id else None
            if existing is not None and existing.write_meta_json:
                old_meta = self._outline.loads_write_meta(existing.write_meta_json)
                if isinstance(old_meta, dict) and "knowledge_ids" in old_meta:
                    base = dict(meta_for_store) if meta_for_store else {}
                    base["knowledge_ids"] = old_meta.get("knowledge_ids") or []
                    meta_for_store = base
            resolved_nodes.append(
                OutlineNode(
                    id=item.id or str(uuid4()),
                    project_id=project_id,
                    parent_id=item.parent_id,
                    title=item.title.strip(),
                    level=item.level,
                    target_words=item.target_words,
                    word_length_basis=item.word_length_basis,
                    sort=item.sort if item.sort else idx,
                    chapter_key=(
                        getattr(existing, "chapter_key", None) if existing is not None else None
                    ),
                    score_refs_json=self._outline.dumps_score_refs(item.score_refs),
                    write_meta_json=self._outline.dumps_write_meta(meta_for_store),
                    knowledge_mode=(
                        existing.knowledge_mode if existing is not None else "inherit"
                    ),
                )
            )
        _validate_outline_parent_refs(resolved_nodes)

        self._outline.replace_all(project_id, resolved_nodes)
        project.outline_revision = int(getattr(project, "outline_revision", 1) or 1) + 1

        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value, ProjectStep.PLAN.value):
            project.current_step = ProjectStep.OUTLINE.value

        self._db.flush()
        content_hash = sha256(
            json.dumps(payload.nodes, default=lambda item: item.model_dump(), ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        record_activity(
            self._db,
            action="outline.replace",
            summary="保存方案目录草稿",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="outline",
            resource_id=project_id,
            project_id=project_id,
            detail={
                **integration_activity_detail(user),
                "old_revision": old_revision,
                "new_revision": int(getattr(project, "outline_revision", 1) or 1),
                "content_hash": content_hash,
                "node_count": len(payload.nodes),
            },
        )
        flat = self._outline.list_flat(project_id)
        if not flat:
            return OutlineTreePublic(
                project_id=project_id,
                nodes=[],
                confirmed=False,
                revision=int(getattr(project, "outline_revision", 1) or 1),
            )
        roots = build_tree(flat, self._outline.loads_score_refs)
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

    def confirm_outline(
        self,
        user: User,
        project_id: str,
        payload: OutlineConfirmRequest | None = None,
    ) -> OutlineConfirmResponse:
        project = assert_project_access(self._db, user, project_id, write=True)
        flat = self._outline.list_flat(project_id)
        if not flat:
            raise OutlineNotFoundError()
        req = payload or OutlineConfirmRequest()
        mode = req.word_length_mode
        segment = req.segment_word_count
        if mode == "fixed" and (segment is None or segment <= 0):
            segment = DEFAULT_SEGMENT_WORDS

        # 智能分配：仅入队 Job，不 advance / 不建章（见技术方案 §7.5.3）
        if mode == "smart":
            self._persist_word_length_meta(project_id, mode=mode, segment_word_count=segment)
            job = self._enqueue_mutating_job(
                JobCreateInput(
                    type=JobType.ALLOC_WORD_LENGTH.value,
                    project_id=project_id,
                    user_id=user.id,
                    payload={"word_length_mode": "smart"},
                )
            )
            return OutlineConfirmResponse(
                project_id=project_id,
                confirmed=False,
                job_id=job.id,
                nodes=None,
            )

        leaves = leaf_nodes(flat)
        with human_outline_write(self._db, project_id, user.id):
            apply_target_words(
                leaves,
                mode=mode,
                segment_word_count=segment,
                score_points=None,
            )
            self._persist_word_length_meta(project_id, mode=mode, segment_word_count=segment)

            project.current_step = advance_project_step(project.current_step, ProjectStep.WRITE)
            ChapterService(self._db).ensure_chapters_for_project(project_id)
            self._db.flush()
            roots = build_tree(flat, self._outline.loads_score_refs)
            return OutlineConfirmResponse(
                project_id=project_id,
                confirmed=True,
                job_id=None,
                nodes=roots,
            )

    def apply_smart_word_length_and_advance(
        self,
        project_id: str,
        *,
        user_id: str | None = None,
        job_id: str | None = None,
        claim=None,
    ) -> dict:
        """Worker：先算 draft_allocations，CAS 成功后再单事务落盘并写 alloc_committed。"""
        from app.domains.jobs.fencing import (
            LeaseLostError,
            job_already_formally_published,
            require_publish,
            write_publication_receipt,
        )
        from app.domains.jobs.models import Job
        from app.domains.outline.word_length import (
            apply_draft_word_allocations,
            draft_llm_gear_assignments,
            draft_smart_weight_gears,
        )
        from app.domains.outline.word_length_llm import assign_gears_via_llm

        project = self._db.get(Project, project_id)
        if project is None:
            raise OutlineGenerateError("项目不存在")
        job_row = self._db.get(Job, job_id) if job_id else None
        if job_row is not None and job_already_formally_published(
            job_row, phase="alloc_committed"
        ):
            from app.domains.jobs.fencing import read_job_result_dict

            existing = read_job_result_dict(job_row)
            return {
                "project_id": project_id,
                "leaf_count": existing.get("leaf_count"),
                "total_words": existing.get("total_words"),
                "used_llm": existing.get("used_llm"),
                "result_source": existing.get("result_source"),
                "formal_published": True,
                "publish_phase": "alloc_committed",
                "resumed_from": "alloc_committed",
            }

        flat = self._outline.list_flat(project_id)
        if not flat:
            raise OutlineNotFoundError()

        leaves = leaf_nodes(flat)
        score_points = self._score_points_map(project_id)
        assignments: dict[str, tuple[int, str]] = {}
        used_llm = False
        if user_id and job_row is not None and leaves:
            try:
                from app.domains.jobs.fencing import ExecutionClaim

                progress_claim = claim if claim is not None else ExecutionClaim.from_job(job_row)
                assignments = assign_gears_via_llm(
                    self._db,
                    job_row,
                    claim=progress_claim,
                    project_id=project_id,
                    user_id=user_id,
                    leaves=leaves,
                    score_points=score_points,
                    load_refs=self._outline.loads_score_refs,
                )
                used_llm = bool(assignments)
            except Exception:  # noqa: BLE001 — 整单降级为权重档
                logger = __import__("logging").getLogger(__name__)
                logger.exception("smart word-length LLM failed project=%s", project_id)
                assignments = {}

        if assignments:
            draft = draft_llm_gear_assignments(
                leaves, assignments, score_points=score_points
            )
            result_source = "llm"
        else:
            draft = draft_smart_weight_gears(leaves, score_points=score_points)
            result_source = "heuristic_fallback"
            if user_id and job_row is not None:
                from app.domains.admin.logging import record_usage
                from app.domains.auth.models import User

                actor = self._db.get(User, user_id)
                record_usage(
                    self._db,
                    user_id=user_id,
                    username=actor.username if actor else None,
                    project_id=project_id,
                    job_id=job_id,
                    operation="alloc_word_length",
                    status="succeeded",
                    fallback="heuristic_fallback",
                )

        # 正式落盘前 CAS；失败必须 rollback，禁止脏 target_words 带出
        if claim is not None and job_row is not None:
            try:
                require_publish(self._db, job_row, claim)
            except LeaseLostError:
                self._db.rollback()
                raise

        total = apply_draft_word_allocations(leaves, draft)
        if project.current_step not in (ProjectStep.WRITE.value, ProjectStep.EXPORT.value):
            project.current_step = advance_project_step(project.current_step, ProjectStep.WRITE)
        ChapterService(self._db).ensure_chapters_for_project(project_id)
        out = {
            "project_id": project_id,
            "leaf_count": len(leaves),
            "total_words": total,
            "used_llm": used_llm,
            "result_source": result_source,
            "draft_allocations": {
                nid: {"gear": gear, "basis": basis} for nid, (gear, basis) in draft.items()
            },
            "formal_published": True,
            "publish_phase": "alloc_committed",
        }
        if claim is not None and job_row is not None:
            write_publication_receipt(
                job_row,
                claim,
                phase="alloc_committed",
                extra=out,
            )
        self._db.commit()
        return out

    def _score_points_map(self, project_id: str) -> dict[str, float]:
        row = self._db.get(ParseResult, project_id)
        if row is None or not row.scores_json:
            return {}
        try:
            raw = json.loads(row.scores_json)
        except json.JSONDecodeError:
            return {}
        if not isinstance(raw, list):
            return {}
        out: dict[str, float] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "").strip()
            if not sid:
                continue
            try:
                pts = float(item.get("points") or 0)
            except (TypeError, ValueError):
                pts = 0.0
            out[sid] = pts
        return out

    def _persist_word_length_meta(
        self,
        project_id: str,
        *,
        mode: str,
        segment_word_count: int | None,
    ) -> None:
        """篇幅档写入 writing_plans.meta_json，供目录统计与写章顶栏同源。"""
        plan = self._db.get(WritingPlan, project_id)
        meta: dict = {}
        if plan and plan.meta_json:
            try:
                parsed = json.loads(plan.meta_json)
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = {}
        meta["word_length_mode"] = mode
        if mode == "smart":
            meta["segment_word_count"] = DEFAULT_SEGMENT_WORDS
        else:
            meta["segment_word_count"] = (
                segment_word_count if segment_word_count and segment_word_count > 0 else DEFAULT_SEGMENT_WORDS
            )
        blob = json.dumps(meta, ensure_ascii=False)
        if plan is None:
            self._db.add(
                WritingPlan(
                    project_id=project_id,
                    content_md="",
                    meta_json=blob,
                    model_ref=None,
                    confirmed=False,
                )
            )
        else:
            plan.meta_json = blob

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
                    word_length_basis=node.word_length_basis,
                    write_meta=node.write_meta,
                )
            )
            if node.children:
                out.extend(self.flatten_tree_for_save(node.children, node.id))
        return out
