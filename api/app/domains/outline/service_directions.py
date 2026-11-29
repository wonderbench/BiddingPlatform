"""方案目录：方向候选与流水线用例（OutlineService 混入）。"""

from __future__ import annotations

import json
from uuid import uuid4


from app.domains.auth.models import User
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.outline.chapter_titles import resolve_outline_chapter_titles
from app.domains.outline.errors import (
    OutlineDirectionNotFoundError,
    OutlineGenerateError,
    OutlinePreviewInvalidError,
)
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.schemas import (
    OutlineDirectionApplyPreviewRequest,
    OutlineDirectionApplyPreviewResponse,
    OutlineDirectionListPublic,
    OutlineDirectionPreviewRequest,
    OutlineDirectionPublic,
    OutlineDirectionRegenerateRequest,
    OutlineDirectionUpdateRequest,
    OutlineGenerateRequest,
    OutlineGenerateResponse,
    OutlinePipelineRequest,
)
from app.domains.outline.tree import nodes_from_preview_subtree
from app.domains.outline.write_lock import (
    human_outline_write,
)
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep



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


class OutlineDirectionMixin:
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
