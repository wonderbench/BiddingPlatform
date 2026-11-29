"""write_chapters 批量撰写 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time

from concurrent.futures import as_completed, ThreadPoolExecutor

from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.models import Job
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.score_coverage import compute_score_coverage
from app.domains.plan.context import build_parse_context
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm.base import LlmCancelled, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts import resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError
from app.domains.chapters.handlers.common import (
    _is_cancel_message,
    _job_cancel_requested,
    _llm_job_parallelism,
    _make_job_id_abort,
    _node_path_titles,
    ChapterJobError,
    PARSE_SNIPPET_LIMIT,
    USER_CANCEL_MESSAGE,
)
from app.domains.chapters.handlers.context import _load_plan_md
from app.domains.chapters.handlers.generate import (
    _finalize_chapter_generation,
    _generate_chapter_content,
    _invoke_chapter_llm,
    _record_chapter_invoke_failure,
    ChapterGenerateResult,
)
from app.domains.chapters.handlers.knowledge_evidence import (
    _publish_knowledge_evidence,
    _serialize_knowledge_hits,
    _serialize_knowledge_hits_from_fragments,
)
from app.domains.chapters.handlers.prepare import _prepare_chapter_generation
from app.domains.chapters.handlers.quality import _chapter_length_stats

logger = logging.getLogger(__name__)


def handle_write_chapters(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    try:
        snapshot = resolve_job_prompt_snapshot(payload, "chapter.write")
    except PromptVersionUnavailableError as exc:
        raise ChapterJobError(exc.message) from exc
    node_ids: list[str] | None = payload.get("node_ids")
    force = bool(payload.get("force"))
    model_ref_override = payload.get("model_ref")

    outline_repo = OutlineRepository(db)
    flat = outline_repo.list_flat(project_id)
    if not flat:
        raise ChapterJobError("方案目录为空，无法编写章节")

    nodes_map = {n.id: n for n in flat}
    leaves = leaf_outline_nodes(flat)
    if node_ids:
        allowed = {n.id for n in leaves}
        target_nodes = [nodes_map[nid] for nid in node_ids if nid in allowed]
        if not target_nodes:
            raise ChapterJobError("未找到可编写的叶子章节")
    else:
        target_nodes = leaves

    chapter_repo = ChapterRepository(db)
    chapter_repo.ensure_for_leaves(project_id, leaves)
    chapters = chapter_repo.list_by_outline_nodes(project_id, [n.id for n in target_nodes])
    by_node = {c.outline_node_id: c for c in chapters}

    # Job 级一次准备：provider + 规划/解析上下文
    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = (
        (defaults.write_model_ref or defaults.plan_model_ref) if defaults else None
    )
    try:
        shared_resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        raise ChapterJobError(exc.message) from exc
    shared_parse_ctx = build_parse_context(
        db, project_id, md_limit=PARSE_SNIPPET_LIMIT, purpose="chapter"
    )
    shared_plan_ctx = _load_plan_md(db, project_id)

    written = 0
    errors: list[str] = []
    knowledge_hits_by_chapter: dict[str, list[dict[str, str]]] = {}
    chapter_metrics: list[dict] = []
    quality_flag_counts: dict[str, int] = {}
    prev_status_by_chapter: dict[str, str] = {}
    job_t0 = time.monotonic()

    def _revert_generating_chapters() -> None:
        for ch in by_node.values():
            if ch.status == ChapterStatus.GENERATING.value:
                ch.status = prev_status_by_chapter.get(ch.id, ChapterStatus.EMPTY.value)
        db.commit()

    work_items: list[tuple] = []
    for node in target_nodes:
        chapter = by_node.get(node.id)
        if chapter is None:
            continue
        if (
            not force
            and (
                getattr(chapter, "locked_from_proposal", False)
                or (
                    chapter.status
                    in (
                        ChapterStatus.DONE.value,
                        ChapterStatus.DRAFT.value,
                    )
                    and (chapter.content_md or "").strip()
                )
            )
        ):
            continue
        work_items.append((node, chapter))

    parallelism = _llm_job_parallelism()

    def _persist_generated(node, chapter, gen: ChapterGenerateResult, expected_version: int) -> bool:
        """版本校验通过后落库；返回是否成功写入。LeaseLost 直接抛出。"""
        nonlocal written
        content = gen.content
        kb_hits = gen.knowledge_hits
        metrics = gen.metrics
        try:
            require_publish(db, job, claim)
        except LeaseLostError as lease_exc:
            _revert_generating_chapters()
            raise ChapterJobError(lease_exc.message) from lease_exc
        db.refresh(chapter)
        if int(chapter.version or 1) != expected_version:
            chapter.status = prev_status_by_chapter.get(
                chapter.id, ChapterStatus.EMPTY.value
            )
            db.commit()
            errors.append(f"「{node.title}」：正文版本已变更，已跳过覆盖")
            return False
        chapter.content_md = content
        chapter.model_used = str(metrics.get("model_ref") or "") or None
        # 按最新上下文（含已确认事实）重新生成，解除事实变更标记
        chapter.content_stale = False
        # 兼容窗：hits 由证据片段推导（无片段时为空数组）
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
        written += 1
        knowledge_hits_by_chapter[chapter.id] = [
            {"id": h.id, "title": h.title} for h in kb_hits
        ]
        q_result = metrics.get("quality") or {}
        q_flags = list(q_result.get("flags") or [])
        for flag in q_flags:
            quality_flag_counts[flag] = quality_flag_counts.get(flag, 0) + 1
        chapter_metrics.append(
            {
                "chapter_id": chapter.id,
                **metrics,
                "quality_flags": q_flags,
                "quality": q_result,
            }
        )
        return True

    def _fail_chapter_isolated(node, chapter, message: str) -> None:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        errors.append(f"「{node.title}」：{message}")

    def _run_serial_item(node, chapter) -> None:
        if _job_cancel_requested(db, job.id):
            _revert_generating_chapters()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        expected_version = int(chapter.version or 1)
        try:
            node_path = _node_path_titles(node, nodes_map)
            gen = _generate_chapter_content(
                db,
                user_id=user_id,
                project_id=project_id,
                chapter=chapter,
                node_title=node.title,
                model_ref_override=model_ref_override,
                rewrite=False,
                claim=claim,
                job_id=job.id,
                outline_node_id=node.id,
                node_path=node_path,
                nodes_map=nodes_map,
                shared_resolved=shared_resolved,
                shared_parse_ctx=shared_parse_ctx,
                shared_plan_ctx=shared_plan_ctx,
                prompt_version=snapshot.version,
                snapshot_biz_type=snapshot.biz_type,
                snapshot_biz_subtype=snapshot.biz_subtype,
                snapshot_biz_detail=snapshot.biz_detail,
                use_snapshot_biz=not snapshot.resolved_at_execution,
            )
            _persist_generated(node, chapter, gen, expected_version)
        except ChapterJobError as exc:
            if _is_cancel_message(exc.message):
                _revert_generating_chapters()
                raise
            # 确定性错误按章隔离，避免整 Job 重试且章节卡在 generating
            if exc.retryable is False:
                _fail_chapter_isolated(node, chapter, exc.message)
                return
            _revert_generating_chapters()
            raise
        except LlmError as exc:
            _fail_chapter_isolated(node, chapter, exc.message)
        except Exception:  # noqa: BLE001
            logger.exception("write chapter failed node=%s", node.id)
            _fail_chapter_isolated(node, chapter, "生成失败")

    # 有界批处理：批内 parallelism>1 时主线程装配、线程池仅 HTTP、主线程落库
    idx = 0
    while idx < len(work_items):
        if _job_cancel_requested(db, job.id):
            _revert_generating_chapters()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        batch = work_items[idx : idx + parallelism]
        idx += parallelism

        for node, chapter in batch:
            prev_status_by_chapter[chapter.id] = chapter.status
            chapter.status = ChapterStatus.GENERATING.value
        db.commit()

        use_parallel = parallelism > 1 and len(batch) > 1
        if not use_parallel:
            for node, chapter in batch:
                _run_serial_item(node, chapter)
            continue

        prepared_batch: list[tuple] = []
        for node, chapter in batch:
            node_path = _node_path_titles(node, nodes_map)
            try:
                prepared = _prepare_chapter_generation(
                    db,
                    user_id=user_id,
                    project_id=project_id,
                    chapter=chapter,
                    node_title=node.title,
                    model_ref_override=model_ref_override,
                    rewrite=False,
                    job_id=job.id,
                    outline_node_id=node.id,
                    node_path=node_path,
                    nodes_map=nodes_map,
                    shared_resolved=shared_resolved,
                    shared_parse_ctx=shared_parse_ctx,
                    shared_plan_ctx=shared_plan_ctx,
                    prompt_version=snapshot.version,
                    snapshot_biz_type=snapshot.biz_type,
                    snapshot_biz_subtype=snapshot.biz_subtype,
                    snapshot_biz_detail=snapshot.biz_detail,
                    use_snapshot_biz=not snapshot.resolved_at_execution,
                )
            except ChapterJobError as exc:
                if _is_cancel_message(exc.message):
                    _revert_generating_chapters()
                    raise
                if exc.retryable is False:
                    _fail_chapter_isolated(node, chapter, exc.message)
                    continue
                _revert_generating_chapters()
                raise
            prepared_batch.append(
                (node, chapter, prepared, int(chapter.version or 1))
            )

        if not prepared_batch:
            continue

        logger.info(
            "write_chapters parallel batch=%s workers=%s project=%s",
            len(prepared_batch),
            parallelism,
            project_id,
        )
        abort_fn = _make_job_id_abort(job.id)
        pool = ThreadPoolExecutor(max_workers=parallelism)
        try:
            futures = {
                pool.submit(
                    _invoke_chapter_llm,
                    rendered=prepared.rendered,
                    resolved=prepared.resolved,
                    should_abort=abort_fn,
                ): i
                for i, (_n, _c, prepared, _ev) in enumerate(prepared_batch)
            }
            for fut in as_completed(futures):
                if _job_cancel_requested(db, job.id):
                    _revert_generating_chapters()
                    raise ChapterJobError(USER_CANCEL_MESSAGE)
                i = futures[fut]
                node, chapter, prepared, expected_version = prepared_batch[i]
                try:
                    llm_out = fut.result()
                except LlmCancelled as exc:
                    _revert_generating_chapters()
                    raise ChapterJobError(USER_CANCEL_MESSAGE) from exc
                except LlmError as exc:
                    _record_chapter_invoke_failure(db, prepared)
                    _fail_chapter_isolated(node, chapter, exc.message)
                    continue
                except Exception:  # noqa: BLE001
                    logger.exception("write chapter failed node=%s", node.id)
                    _fail_chapter_isolated(node, chapter, "生成失败")
                    continue
                try:
                    gen = _finalize_chapter_generation(db, prepared, llm_out)
                    _persist_generated(node, chapter, gen, expected_version)
                except ChapterJobError as exc:
                    if _is_cancel_message(exc.message):
                        _revert_generating_chapters()
                        raise
                    if exc.retryable is False:
                        _fail_chapter_isolated(node, chapter, exc.message)
                        continue
                    _revert_generating_chapters()
                    raise
                except LlmError as exc:
                    _fail_chapter_isolated(node, chapter, exc.message)
                except Exception:  # noqa: BLE001
                    logger.exception("write chapter failed node=%s", node.id)
                    _fail_chapter_isolated(node, chapter, "生成失败")
        finally:
            # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
            pool.shutdown(wait=True, cancel_futures=True)

    if _job_cancel_requested(db, job.id):
        _revert_generating_chapters()
        raise ChapterJobError(USER_CANCEL_MESSAGE)

    if errors and written == 0:
        raise ChapterJobError(
            "章节编写失败：" + "；".join(errors),
            retryable=False,
        )

    coverage = compute_score_coverage(db, project_id)
    length_stats = _chapter_length_stats(db, project_id, [n.id for n in target_nodes])
    job_duration_ms = round((time.monotonic() - job_t0) * 1000, 1)
    result: dict = {
        "project_id": project_id,
        "written": written,
        "write_batch_size": parallelism,
        "llm_parallelism": parallelism,
        "job_duration_ms": job_duration_ms,
        **coverage.to_dict(),
        **length_stats,
    }
    if chapter_metrics:
        result["chapter_metrics"] = chapter_metrics
        result["ttft_ms_avg"] = round(
            sum(m["ttft_ms"] for m in chapter_metrics if m.get("ttft_ms"))
            / max(1, sum(1 for m in chapter_metrics if m.get("ttft_ms"))),
            1,
        )
        result["est_cost_cny"] = round(
            sum(float(m.get("est_cost_cny") or 0) for m in chapter_metrics), 6
        )
    if quality_flag_counts:
        result["quality_flag_counts"] = quality_flag_counts
    if knowledge_hits_by_chapter:
        result["knowledge_hits_by_chapter"] = knowledge_hits_by_chapter
    if errors:
        result["errors"] = errors
    if snapshot.resolved_at_execution:
        result["resolved_at_execution"] = True
    result["prompt_key"] = snapshot.key
    result["prompt_version"] = snapshot.version
    if written > 0:
        result["formal_published"] = True
    return result
