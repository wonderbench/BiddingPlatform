"""编写方向的 LLM 调用、分批与结果校验。"""

from __future__ import annotations

import time

from sqlalchemy.orm import Session
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.plan.prompt_inputs import build_directions_prompt_inputs
from app.domains.outline.direction_structure import (
    direction_content_is_structured,
    structure_retry_hint,
)
from app.domains.outline.llm_schemas import DirectionsLlmOutput
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.stream_peek import peek_direction_content, peek_preview_items
from app.domains.jobs.progress import merge_job_snapshot
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import LlmCancelled, LlmError, LlmResult
from app.integrations.llm.json_util import extract_and_validate_object, reject_if_finish_length
from app.integrations.llm.prompts.outline import (
    direction_char_budget,
    direction_char_budget_for_titles,
    render_outline_directions,
    render_outline_generate,
    theme_block_budget,
    theme_block_budget_for_titles,
)
from app.integrations.llm.prompts import RenderedPrompt
from app.integrations.llm.structured_chat import chat_structured_stream

from app.domains.outline.handlers.common import (
    _checkpoint,
    _DIR_STREAM_MIN_CHARS,
    _DIR_STREAM_MIN_SEC,
    _make_stream_abort,
    logger,
    OutlineJobError,
)
from app.domains.outline.handlers.drafts import (
    _apply_directions_llm,
    _direction_draft_dict,
    _DraftDirection,
)


def _invoke_directions_llm(
    *,
    rendered: RenderedPrompt,
    resolved,
    should_abort=None,
) -> LlmResult:
    """纯 HTTP 调用，可供线程池并行；不触碰主线程 DB Session。"""
    return chat_structured_stream(
        messages=list(rendered.messages),
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        protocol=resolved.protocol,
        temperature=rendered.temperature,
        max_tokens=rendered.max_tokens,
        on_delta=None,
        should_abort=should_abort,
        want_json=True,
        disable_thinking=True,
    )


def _prepare_directions_batch_render(
    db: Session,
    project_id: str,
    *,
    chapters: list[tuple[str, str]],
    plan_text: str,
    user_requirements: str = "",
    prompt_version: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
) -> tuple:
    """主线程装配上下文与 RenderedPrompt。返回 (DirectionsPromptInputs, RenderedPrompt)。"""
    inputs = build_directions_prompt_inputs(
        db, project_id, chapters=chapters, plan_text=plan_text
    )
    d_min, d_max = direction_char_budget_for_titles([t for _, t in chapters])
    t_min, t_max = theme_block_budget_for_titles([t for _, t in chapters])
    rendered = render_outline_directions(
        chapters_payload=inputs.chapters_payload,
        plan_excerpt=inputs.plan_excerpt,
        relevant_context=inputs.relevant_context,
        user_requirements=user_requirements,
        chapter_count=len(chapters),
        direction_chars_min=d_min,
        direction_chars_max=d_max,
        theme_blocks_min=t_min,
        theme_blocks_max=t_max,
        biz_type=biz_type if biz_type is not None else inputs.biz.biz_type,
        biz_subtype=biz_subtype if biz_subtype is not None else inputs.biz.biz_subtype,
        biz_detail=biz_detail if biz_detail is not None else inputs.biz.biz_detail,
        version=prompt_version,
    )
    if inputs.context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    return inputs, rendered


def _outline_messages(
    *,
    plan_text: str,
    parse_ctx: str,
    basis_mode: str,
    catalog: list[str],
    catalog_style: str | None = None,
    catalog_level: int | None = None,
    chapter_depths: dict[str, int] | None = None,
    catalog_chapters: list[str] | None = None,
    directions_block: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    score_catalog: str = "",
    hard_facts: str = "",
    context_truncated: bool = False,
    version: str | None = None,
) -> RenderedPrompt:
    """按目录依据模式装配 RenderedPrompt（outline.generate）。"""
    effective = basis_mode if (basis_mode == "score" or catalog) else "score"
    max_level = catalog_level if catalog_level is not None else 4
    chapters = catalog_chapters or catalog or []
    chapter_n = len([c for c in chapters if str(c).strip()])
    rendered = render_outline_generate(
        catalog_basis=parse_ctx if "目录依据" in (parse_ctx or "") else (
            f"目录依据模式：{effective}\n" + "\n".join(f"- {c}" for c in catalog)
        ),
        directions=directions_block or "（无）",
        plan_excerpt=plan_text,
        score_catalog=score_catalog or parse_ctx,
        hard_facts=hard_facts or "（无）",
        basis_mode=effective,
        catalog_style=catalog_style or "通用",
        target_depth=max_level,
        chapter_count=chapter_n or max(1, len(catalog) or 8),
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        version=version,
    )
    if context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    return rendered


def _llm_direction_content(
    *,
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    user_id: str,
    project_id: str,
    resolved,
    chapter_title: str,
    plan_text: str,
    parse_ctx: str,
    current_content: str | None,
    extra_require: str | None,
    operation: str,
    direction_id: str | None = None,
    stream_commit: bool = False,
) -> str:
    """单章编写方向一次 LLM 调用；走 outline.directions v2。"""
    # 回传服务端 chapter_key；无 key 时才退回 direction_id
    direction_row = None
    if direction_id:
        direction_row = OutlineRepository(db).get_direction(project_id, direction_id)
    cid = (
        (getattr(direction_row, "chapter_key", None) or "").strip()
        if direction_row is not None
        else ""
    ) or (direction_id or "ch1")
    inputs = build_directions_prompt_inputs(
        db,
        project_id,
        chapters=[(cid, chapter_title)],
        plan_text=plan_text,
    )
    extra = (extra_require or "").strip()
    if current_content:
        extra = (extra + "\n" if extra else "") + f"当前编写方向参考：\n{(current_content or '')[:700]}"
    d_min, d_max = direction_char_budget(chapter_title)
    t_min, t_max = theme_block_budget(chapter_title)
    rendered = render_outline_directions(
        chapters_payload=inputs.chapters_payload,
        plan_excerpt=inputs.plan_excerpt,
        relevant_context=inputs.relevant_context or parse_ctx,
        user_requirements=extra,
        chapter_count=1,
        direction_chars_min=d_min,
        direction_chars_max=d_max,
        theme_blocks_min=t_min,
        theme_blocks_max=t_max,
        biz_type=inputs.biz.biz_type,
        biz_subtype=inputs.biz.biz_subtype,
        biz_detail=inputs.biz.biz_detail,
    )

    last_commit_len = 0
    last_commit_at = 0.0

    def _on_delta(accumulated: str) -> None:
        """流式只推 SSE；正式 content_md 由调用方在成功后写入。"""
        nonlocal last_commit_len, last_commit_at
        if not stream_commit or not direction_id:
            return
        body = peek_direction_content(accumulated)
        if not body:
            return
        now = time.monotonic()
        grew = len(body) - last_commit_len
        first = last_commit_len == 0
        if (
            not first
            and grew < _DIR_STREAM_MIN_CHARS
            and (now - last_commit_at) < _DIR_STREAM_MIN_SEC
        ):
            return
        last_commit_len = len(body)
        last_commit_at = now
        merge_job_snapshot(
            db,
            job,
            claim,
            stream=operation,
            direction_id=direction_id,
            chars=len(body),
            stream_text=body[-800:] if len(body) > 800 else body,
        )

    try:
        # 编写方向为 JSON 结构化输出，走能力感知入口（关 thinking + json_object）
        llm_out = chat_structured_stream(
            messages=list(rendered.messages),
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            protocol=resolved.protocol,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_on_delta,
            should_abort=_make_stream_abort(db, job),
            want_json=True,
            disable_thinking=True,
        )
        raw = llm_out.content
    except LlmCancelled as exc:
        raise OutlineJobError("用户取消", retryable=True) from exc
    except LlmError as exc:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=operation,
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
        )
        raise OutlineJobError(exc.message) from exc

    actor = db.get(User, user_id)
    try:
        reject_if_finish_length(llm_out, kind="编写方向")
        dto = extract_and_validate_object(raw or "", model=DirectionsLlmOutput, kind="编写方向")
        dto.assert_matches_chapters([(cid, chapter_title)])
        content = dto.items[0].content.strip()
    except (LlmError, ValueError, IndexError) as exc:
        # 有服务端 key 时禁止非结构化/下标回退，避免错章写入
        raise OutlineJobError(str(exc) if not isinstance(exc, LlmError) else exc.message) from exc
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        finish_reason=llm_out.finish_reason,
        industry_profile=rendered.industry_profile_version,
    )

    if not content:
        raise OutlineJobError("模型未返回编写方向正文")
    return content


def _generate_direction_content_with_retry(
    *,
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    user_id: str,
    project_id: str,
    resolved,
    chapter_title: str,
    plan_text: str,
    parse_ctx: str,
    current_content: str | None,
    extra_require: str | None,
    operation: str,
    direction_id: str | None = None,
    stream_commit: bool = False,
) -> str:
    """生成单章方向；结构不合格时带 structure_retry_hint 再试一次。"""
    content = _llm_direction_content(
        db=db,
        job=job,
        claim=claim,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        chapter_title=chapter_title,
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        current_content=current_content,
        extra_require=extra_require,
        operation=operation,
        direction_id=direction_id,
        stream_commit=stream_commit,
    )
    if direction_content_is_structured(content):
        return content

    hint = structure_retry_hint(chapter_title)
    retry_extra = hint
    if extra_require and extra_require.strip():
        retry_extra = f"{extra_require.strip()}\n{hint}"
    logger.info(
        "direction structure weak, retry once project=%s title=%s",
        project_id,
        chapter_title[:40],
    )
    try:
        return _llm_direction_content(
            db=db,
            job=job,
            claim=claim,
            user_id=user_id,
            project_id=project_id,
            resolved=resolved,
            chapter_title=chapter_title,
            plan_text=plan_text,
            parse_ctx=parse_ctx,
            current_content=content,
            extra_require=retry_extra,
            operation=f"{operation}_retry",
            direction_id=direction_id,
            stream_commit=stream_commit,
        )
    except OutlineJobError:
        # 重试失败仍保留首轮结果，避免整批 Job 失败
        return content


def _llm_directions_batch(
    *,
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    user_id: str,
    project_id: str,
    resolved,
    chapters: list[tuple[str, str]],
    plan_text: str,
    operation: str,
    direction_rows: list | None = None,
    all_drafts: list[_DraftDirection] | None = None,
    user_requirements: str = "",
    prompt_version: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    allow_stream: bool = True,
) -> list[dict]:
    """一次生成多章编写方向（小批量）；输出 DirectionsLlmOutput。流式只写 checkpoint。"""
    inputs, rendered = _prepare_directions_batch_render(
        db,
        project_id,
        chapters=chapters,
        plan_text=plan_text,
        user_requirements=user_requirements,
        prompt_version=prompt_version,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
    )

    last_item_n = 0
    last_commit_at = 0.0
    rows = direction_rows or []
    checkpoint_source = all_drafts if all_drafts is not None else rows

    def _on_batch_delta(accumulated: str) -> None:
        nonlocal last_item_n, last_commit_at
        if not rows:
            return
        items = peek_preview_items(accumulated)
        if not items:
            return
        now = time.monotonic()
        if len(items) <= last_item_n and (now - last_commit_at) < 0.35:
            return
        _apply_directions_llm(rows, items)
        last_item_n = len(items)
        last_commit_at = now
        # 草稿进度入 Job.result，勿写正式 OutlineDirection
        draft_payload = (
            [_direction_draft_dict(d) for d in checkpoint_source]
            if checkpoint_source and hasattr(checkpoint_source[0], "content_md")
            else []
        )
        _checkpoint(
            db,
            job,
            claim,
            stream="directions_batch",
            item_count=last_item_n,
            chapter_titles=[getattr(d, "title", "") for d in rows[:last_item_n]],
            draft_directions=draft_payload,
        )

    try:
        llm_out = chat_structured_stream(
            messages=list(rendered.messages),
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            protocol=resolved.protocol,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_on_batch_delta if (allow_stream and rows) else None,
            should_abort=_make_stream_abort(db, job),
            want_json=True,
            disable_thinking=True,
        )
        raw = llm_out.content
    except LlmCancelled as exc:
        raise OutlineJobError("用户取消", retryable=True) from exc
    except LlmError as exc:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=operation,
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
            context_truncated=rendered.context_truncated,
        )
        raise OutlineJobError(exc.message) from exc

    return _finalize_directions_llm_result(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        operation=operation,
        rendered=rendered,
        inputs=inputs,
        llm_out=llm_out,
        raw=raw,
    )


def _finalize_directions_llm_result(
    *,
    db: Session,
    job: Job,
    user_id: str,
    project_id: str,
    resolved,
    operation: str,
    rendered: RenderedPrompt,
    inputs,
    llm_out: LlmResult,
    raw: str | None,
) -> list[dict]:
    """校验方向 JSON 并记账；供串行与并行路径复用。"""
    actor = db.get(User, user_id)
    try:
        reject_if_finish_length(llm_out, kind="编写方向")
    except LlmError as exc:
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=operation,
            status="failed",
            error_code="finish_length",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(raw or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            context_truncated=rendered.context_truncated,
        )
        raise OutlineJobError(exc.message, retryable=False) from exc

    try:
        dto = extract_and_validate_object(raw or "", model=DirectionsLlmOutput, kind="编写方向")
        dto.assert_matches_chapters(inputs.expected)
        items = [x.model_dump() for x in dto.items]
        validation_status = "passed"
    except (LlmError, ValueError) as exc:
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=operation,
            status="failed",
            error_code="validation",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            finish_reason=llm_out.finish_reason,
            validation_status="failed",
        )
        raise OutlineJobError(str(exc)) from exc

    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(raw or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        validation_status=validation_status,
        industry_profile=rendered.industry_profile_version,
    )
    return items
