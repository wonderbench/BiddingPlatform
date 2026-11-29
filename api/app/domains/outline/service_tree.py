"""方案目录：整树读取、替换与确认用例（OutlineService 混入）。"""

from __future__ import annotations

import json
from hashlib import sha256
from uuid import uuid4


from app.domains.auth.models import User
from app.domains.auth.integration_tokens import integration_activity_detail
from app.domains.admin.logging import record_activity
from app.domains.chapters.service import ChapterService
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.outline.errors import (
    OutlineBusyError,
    OutlineVersionConflictError,
    OutlineGenerateError,
    OutlineNotFoundError,
)
from app.domains.outline.models import OutlineNode
from app.domains.outline.schemas import (
    OutlineConfirmRequest,
    OutlineConfirmResponse,
    OutlineReplaceRequest,
    OutlineTreePublic,
)
from app.domains.outline.tree import build_tree
from app.domains.outline.write_lock import (
    human_outline_write,
)
from app.domains.outline.word_length import (
    DEFAULT_SEGMENT_WORDS,
    apply_target_words,
    leaf_nodes,
)
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, advance_project_step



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


class OutlineTreeMixin:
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
