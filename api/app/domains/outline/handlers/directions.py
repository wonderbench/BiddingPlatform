"""编写方向 Job 处理器（整批 / 单章重生）。"""

from __future__ import annotations

import json
from concurrent.futures import as_completed, ThreadPoolExecutor

from sqlalchemy.orm import Session
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.plan.prompt_inputs import load_project_biz
from app.domains.outline.direction_structure import direction_content_is_structured
from app.domains.outline.repository import OutlineRepository
from app.integrations.llm.base import LlmCancelled
from app.integrations.llm.prompts import RenderedPrompt, resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError

from app.domains.outline.handlers.common import (
    _biz_from_snapshot,
    _checkpoint,
    _effective_payload,
    _llm_job_parallelism,
    _make_job_id_abort,
    _raise_if_cancelled,
    _read_job_result_dict,
    _resolve_llm,
    logger,
    OutlineJobError,
)
from app.domains.outline.handlers.directions_llm import (
    _finalize_directions_llm_result,
    _generate_direction_content_with_retry,
    _invoke_directions_llm,
    _llm_directions_batch,
    _prepare_directions_batch_render,
)
from app.domains.outline.handlers.drafts import (
    _apply_directions_llm,
    _direction_draft_dict,
    _directions_from_drafts,
    _DraftDirection,
    _init_direction_drafts,
    _pack_direction_batches,
)


def handle_gen_outline_direction_one(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id or not user_id:
        raise OutlineJobError("Job 缺少 project_id 或 user_id")

    payload = json.loads(job.payload_json or "{}")
    direction_id = str(payload.get("direction_id") or "")
    if not direction_id:
        raise OutlineJobError("Job 缺少 direction_id")

    repo = OutlineRepository(db)
    direction = repo.get_direction(project_id, direction_id)
    if direction is None:
        raise OutlineJobError("编写方向不存在")

    resolved = _resolve_llm(db, user_id, job, payload)

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划。）"
    parse_ctx = build_parse_context(db, project_id, md_limit=2800, purpose="directions")
    # 正式 content_md 保留至成功发布；流式走 Job 进度，失败不擦旧文
    prior = direction.content_md or ""
    content = _generate_direction_content_with_retry(
        db=db,
        job=job,
        claim=claim,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        chapter_title=direction.title,
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        current_content=prior,
        extra_require=direction.extra_require,
        operation="gen_outline_direction_one",
        direction_id=direction.id,
        stream_commit=True,
    )

    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        raise OutlineJobError(exc.message) from exc
    direction.content_md = content
    db.commit()
    return {
        "project_id": project_id,
        "direction_id": direction_id,
        "model_ref": resolved.model_ref,
        "structured": direction_content_is_structured(content),
        "formal_published": True,
    }


def handle_gen_outline_directions(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    *,
    publish: bool = True,
    prompt_snapshot_override: dict | None = None,
) -> dict:
    """批量编写方向：草稿累积于 Job.result；仅成功且 publish=True 时替换正式表。"""
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if not user_id:
        raise OutlineJobError("Job 缺少 user_id")

    repo = OutlineRepository(db)
    payload = json.loads(job.payload_json or "{}")
    prior = _read_job_result_dict(job).get("draft_directions")
    drafts = _init_direction_drafts(
        payload,
        repo,
        project_id,
        prior_drafts=prior if isinstance(prior, list) else None,
    )

    effective = _effective_payload(payload, prompt_snapshot_override)
    try:
        snapshot = resolve_job_prompt_snapshot(effective, "outline.directions")
    except PromptVersionUnavailableError as exc:
        raise OutlineJobError(exc.message) from exc
    resolved = _resolve_llm(db, user_id, job, payload)

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划。）"
    parse_ctx = build_parse_context(db, project_id, md_limit=1800, purpose="directions")
    biz = load_project_biz(db, project_id)
    biz_type, biz_subtype, biz_detail = _biz_from_snapshot(snapshot, biz)

    _checkpoint(
        db,
        job,
        claim,
        stream="gen_outline_directions",
        draft_directions=[_direction_draft_dict(d) for d in drafts],
        phase="started",
    )

    count = 0
    structured_n = 0
    pending_chunks: list[list[_DraftDirection]] = []
    for raw_chunk in _pack_direction_batches(drafts):
        # Job 重试时跳过已有结构化内容的章，避免从头重生成
        chunk = [
            d
            for d in raw_chunk
            if not (
                (d.content_md or "").strip()
                and direction_content_is_structured(d.content_md or "")
            )
        ]
        for d in raw_chunk:
            if d not in chunk and direction_content_is_structured(d.content_md or ""):
                count += 1
                structured_n += 1
        if chunk:
            pending_chunks.append(chunk)

    def _fallback_chunk_serial(chunk: list[_DraftDirection]) -> None:
        for direction in chunk:
            direction.content_md = _generate_direction_content_with_retry(
                db=db,
                job=job,
                claim=claim,
                user_id=user_id,
                project_id=project_id,
                resolved=resolved,
                chapter_title=direction.title,
                plan_text=plan_text,
                parse_ctx=parse_ctx,
                current_content=None,
                extra_require=direction.extra_require,
                operation="gen_outline_directions",
                direction_id=direction.id,
                stream_commit=True,
            )

    def _repair_and_tally(chunk: list[_DraftDirection]) -> None:
        nonlocal count, structured_n
        for direction in chunk:
            content = (direction.content_md or "").strip()
            if not content or not direction_content_is_structured(content):
                direction.content_md = _generate_direction_content_with_retry(
                    db=db,
                    job=job,
                    claim=claim,
                    user_id=user_id,
                    project_id=project_id,
                    resolved=resolved,
                    chapter_title=direction.title,
                    plan_text=plan_text,
                    parse_ctx=parse_ctx,
                    current_content=content or None,
                    extra_require=direction.extra_require,
                    operation="gen_outline_directions",
                    direction_id=direction.id,
                    stream_commit=True,
                )
            count += 1
            if direction_content_is_structured(direction.content_md or ""):
                structured_n += 1

    parallelism = _llm_job_parallelism()
    use_parallel = parallelism > 1 and len(pending_chunks) > 1

    if not use_parallel:
        for chunk in pending_chunks:
            _raise_if_cancelled(db, job)
            chapter_pairs = [((d.chapter_key or d.id), d.title) for d in chunk]
            try:
                raw_items = _llm_directions_batch(
                    db=db,
                    job=job,
                    claim=claim,
                    user_id=user_id,
                    project_id=project_id,
                    resolved=resolved,
                    chapters=chapter_pairs,
                    plan_text=plan_text,
                    operation="gen_outline_directions_batch",
                    direction_rows=chunk,
                    all_drafts=drafts,
                    prompt_version=snapshot.version,
                    biz_type=biz_type,
                    biz_subtype=biz_subtype,
                    biz_detail=biz_detail,
                    allow_stream=True,
                )
                _apply_directions_llm(chunk, raw_items)
            except OutlineJobError as exc:
                if "用户取消" in (exc.message or ""):
                    raise
                logger.warning(
                    "directions batch failed, fallback serial project=%s titles=%s",
                    project_id,
                    [d.title for d in chunk],
                )
                _fallback_chunk_serial(chunk)
            _repair_and_tally(chunk)
            _checkpoint(
                db,
                job,
                claim,
                stream="gen_outline_directions",
                draft_directions=[_direction_draft_dict(d) for d in drafts],
                phase="batch",
                count=count,
                structured_count=structured_n,
            )
    else:
        # 主线程装配 prompt；线程池仅并行 HTTP；落库/校验回主线程
        prepared: list[tuple[list[_DraftDirection], list[tuple[str, str]], object, RenderedPrompt]] = []
        for chunk in pending_chunks:
            chapter_pairs = [((d.chapter_key or d.id), d.title) for d in chunk]
            inputs, rendered = _prepare_directions_batch_render(
                db,
                project_id,
                chapters=chapter_pairs,
                plan_text=plan_text,
                prompt_version=snapshot.version,
                biz_type=biz_type,
                biz_subtype=biz_subtype,
                biz_detail=biz_detail,
            )
            prepared.append((chunk, chapter_pairs, inputs, rendered))

        logger.info(
            "directions parallel batches=%s workers=%s project=%s",
            len(prepared),
            parallelism,
            project_id,
        )
        abort_fn = _make_job_id_abort(job.id)
        pool = ThreadPoolExecutor(max_workers=parallelism)
        try:
            futures = {
                pool.submit(
                    _invoke_directions_llm,
                    rendered=rendered,
                    resolved=resolved,
                    should_abort=abort_fn,
                ): idx
                for idx, (_c, _p, _i, rendered) in enumerate(prepared)
            }
            for fut in as_completed(futures):
                _raise_if_cancelled(db, job)
                idx = futures[fut]
                chunk, _pairs, inputs, rendered = prepared[idx]
                try:
                    llm_out = fut.result()
                    raw_items = _finalize_directions_llm_result(
                        db=db,
                        job=job,
                        user_id=user_id,
                        project_id=project_id,
                        resolved=resolved,
                        operation="gen_outline_directions_batch",
                        rendered=rendered,
                        inputs=inputs,
                        llm_out=llm_out,
                        raw=llm_out.content,
                    )
                    _apply_directions_llm(chunk, raw_items)
                except LlmCancelled as exc:
                    raise OutlineJobError("用户取消", retryable=True) from exc
                except OutlineJobError as exc:
                    if "用户取消" in (exc.message or ""):
                        raise
                    logger.warning(
                        "directions batch failed, fallback serial project=%s titles=%s",
                        project_id,
                        [d.title for d in chunk],
                    )
                    _fallback_chunk_serial(chunk)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "directions parallel invoke failed project=%s titles=%s err=%s",
                        project_id,
                        [d.title for d in chunk],
                        exc,
                    )
                    _fallback_chunk_serial(chunk)
                _repair_and_tally(chunk)
                _checkpoint(
                    db,
                    job,
                    claim,
                    stream="gen_outline_directions",
                    draft_directions=[_direction_draft_dict(d) for d in drafts],
                    phase="batch",
                    count=count,
                    structured_count=structured_n,
                    parallel=True,
                )
        finally:
            # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
            pool.shutdown(wait=True, cancel_futures=True)

    draft_dicts = [_direction_draft_dict(d) for d in drafts]
    result: dict = {
        "project_id": project_id,
        "count": count,
        "structured_count": structured_n,
        "model_ref": resolved.model_ref,
        "prompt_key": snapshot.key,
        "prompt_version": snapshot.version,
        "draft_directions": draft_dicts,
        **({"resolved_at_execution": True} if snapshot.resolved_at_execution else {}),
    }

    if not publish:
        _checkpoint(db, job, claim, draft_directions=draft_dicts, phase="directions_ready")
        return result

    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
        with db.begin_nested():
            repo.replace_directions(project_id, _directions_from_drafts(project_id, drafts))
        db.commit()
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except Exception:
        db.rollback()
        raise
    result["formal_published"] = True
    return result
