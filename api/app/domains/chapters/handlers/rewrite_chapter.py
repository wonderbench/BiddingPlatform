"""rewrite_chapter 单章改写 Job 处理器。"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.repository import ChapterRepository
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.models import Job
from app.domains.outline.repository import OutlineRepository
from app.integrations.llm.base import LlmError
from app.integrations.llm.prompts import resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError
from app.domains.chapters.handlers.common import (
    _is_cancel_message,
    _job_cancel_requested,
    _node_path_titles,
    _node_title,
    ChapterJobError,
    USER_CANCEL_MESSAGE,
)
from app.domains.chapters.handlers.generate import _generate_chapter_content
from app.domains.chapters.handlers.knowledge_evidence import (
    _publish_knowledge_evidence,
    _serialize_knowledge_hits,
    _serialize_knowledge_hits_from_fragments,
)

logger = logging.getLogger(__name__)


def handle_rewrite_chapter(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    try:
        snapshot = resolve_job_prompt_snapshot(payload, "chapter.rewrite")
    except PromptVersionUnavailableError as exc:
        raise ChapterJobError(exc.message) from exc
    chapter_id = payload.get("chapter_id")
    if not chapter_id:
        raise ChapterJobError("Job 缺少 chapter_id")
    rewrite_requirements = ""
    raw_req = payload.get("requirements")
    if isinstance(raw_req, str):
        rewrite_requirements = raw_req.strip()

    chapter_repo = ChapterRepository(db)
    chapter = chapter_repo.get_for_project(project_id, chapter_id)
    if chapter is None:
        raise ChapterJobError("章节不存在")

    flat = OutlineRepository(db).list_flat(project_id)
    nodes_map = {n.id: n for n in flat}
    outline_node = nodes_map.get(chapter.outline_node_id)
    node_title = outline_node.title if outline_node else _node_title(nodes_map, chapter.outline_node_id)
    node_path = _node_path_titles(outline_node, nodes_map) if outline_node else None

    expected_version = int(chapter.version or 1)
    prev_status = chapter.status
    if prev_status == ChapterStatus.GENERATING.value:
        prev_status = (
            ChapterStatus.DRAFT.value
            if (chapter.content_md or "").strip()
            else ChapterStatus.EMPTY.value
        )
    chapter.status = ChapterStatus.GENERATING.value
    db.commit()
    kb_hits: list = []
    metrics: dict = {}

    def _revert_rewrite_generating() -> None:
        chapter.status = prev_status
        db.commit()

    try:
        gen = _generate_chapter_content(
            db,
            user_id=user_id,
            project_id=project_id,
            chapter=chapter,
            node_title=node_title,
            model_ref_override=payload.get("model_ref"),
            rewrite=True,
            claim=claim,
            job_id=job.id,
            outline_node_id=chapter.outline_node_id,
            node_path=node_path,
            nodes_map=nodes_map,
            prompt_version=snapshot.version,
            snapshot_biz_type=snapshot.biz_type,
            snapshot_biz_subtype=snapshot.biz_subtype,
            snapshot_biz_detail=snapshot.biz_detail,
            use_snapshot_biz=not snapshot.resolved_at_execution,
            rewrite_requirements=rewrite_requirements,
        )
        content = gen.content
        kb_hits = gen.knowledge_hits
        metrics = gen.metrics
        if _job_cancel_requested(db, job.id):
            _revert_rewrite_generating()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        try:
            require_publish(db, job, claim)
        except LeaseLostError as exc:
            _revert_rewrite_generating()
            raise ChapterJobError(exc.message) from exc
        db.refresh(chapter)
        if int(chapter.version or 1) != expected_version:
            chapter.status = (
                ChapterStatus.DRAFT.value
                if (chapter.content_md or "").strip()
                else ChapterStatus.EMPTY.value
            )
            db.commit()
            raise ChapterJobError("正文版本已变更，已取消发布", retryable=False)
        chapter.content_md = content
        chapter.model_used = str(metrics.get("model_ref") or "") or None
        # 按最新上下文（含已确认事实）重新生成，解除事实变更标记
        chapter.content_stale = False
        chapter.knowledge_hits_json = (
            _serialize_knowledge_hits_from_fragments(gen.fragments)
            if gen.fragments
            else _serialize_knowledge_hits(kb_hits)
        )
        chapter.status = ChapterStatus.DRAFT.value
        chapter.version += 1
        from app.domains.images.refs import sync_chapter_image_refs

        sync_chapter_image_refs(db, chapter.id, content)
        _publish_knowledge_evidence(
            db,
            chapter=chapter,
            job_id=job.id,
            fragments=gen.fragments,
            retrieval_mode=gen.retrieval_mode,
            unused_reason=gen.unused_reason,
            retriever_version=gen.retriever_version,
        )
        db.commit()
    except LlmError as exc:
        # 正式稿未在流式中改写
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        raise ChapterJobError(exc.message, retryable=False) from exc
    except ChapterJobError as exc:
        # 取消路径已回退；确定性错误置 failed，避免卡在 generating
        if chapter.status == ChapterStatus.GENERATING.value:
            if _is_cancel_message(exc.message):
                _revert_rewrite_generating()
            elif exc.retryable is False:
                chapter.status = ChapterStatus.FAILED.value
                db.commit()
            else:
                _revert_rewrite_generating()
        raise
    except Exception as exc:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        logger.exception("rewrite chapter failed id=%s", chapter_id)
        raise ChapterJobError("章节重写失败") from exc

    q_result = metrics.get("quality") or {}
    out = {
        "chapter_id": chapter_id,
        "chars": len(chapter.content_md),
        "knowledge_hits": [{"id": h.id, "title": h.title} for h in kb_hits],
        "quality_flags": list(q_result.get("flags") or []),
        "quality": q_result,
        **metrics,
    }
    if snapshot.resolved_at_execution:
        out["resolved_at_execution"] = True
    out["formal_published"] = True
    return out
