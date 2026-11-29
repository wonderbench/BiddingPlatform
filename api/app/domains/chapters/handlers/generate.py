"""单章生成：LLM 调用、流式增量落库、结果收尾与用量记录。"""

from __future__ import annotations

import time

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.chapters.models import Chapter
from app.domains.chapters.validators import is_repairable_only
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.jobs.progress import publish_job_progress
from app.domains.knowledge.matching import KnowledgeFragment, RETRIEVER_VERSION
from app.domains.outline.models import OutlineNode
from app.integrations.llm.base import LlmCancelled, LlmError, LlmResult
from app.integrations.llm.cost_estimate import estimate_cost_cny, tokens_per_sec
from app.integrations.llm.credentials import ResolvedLlm
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.chapter import target_char_bounds
from app.domains.chapters.handlers.common import (
    _make_job_id_abort,
    ChapterJobError,
    USER_CANCEL_MESSAGE,
)
from app.domains.chapters.handlers.context import _chapter_score_coverage
from app.domains.chapters.handlers.prepare import _ChapterPrepared, _prepare_chapter_generation
from app.domains.chapters.handlers.quality import _attempt_markdown_repair, _chapter_quality_flags


# 流式撰写：正文增量落库阈值（字数或时间）— 优先可见进度
STREAM_COMMIT_MIN_CHARS = 120
STREAM_COMMIT_MIN_SEC = 0.35


def _record_chapter_usage(
    db: Session,
    prepared: _ChapterPrepared,
    llm_out: LlmResult,
    *,
    status: str,
    operation: str | None = None,
    error_code: str | None = None,
) -> None:
    actor = db.get(User, prepared.user_id)
    rendered = prepared.rendered
    resolved = prepared.resolved
    record_usage(
        db,
        user_id=prepared.user_id,
        username=actor.username if actor else None,
        project_id=prepared.project_id,
        job_id=prepared.job_id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation or prepared.operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status=status,
        error_code=error_code,
        duration_ms=llm_out.duration_ms,
        ttft_ms=llm_out.ttft_ms,
        est_cost_cny=estimate_cost_cny(
            model=resolved.model_id,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
        )
        if status == "succeeded"
        else None,
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        retries=llm_out.retries,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(llm_out.content or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        industry_profile=rendered.industry_profile_version,
    )


@dataclass
class ChapterGenerateResult:
    content: str
    knowledge_hits: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    fragments: list[KnowledgeFragment] = field(default_factory=list)
    retrieval_mode: str = "auto"
    unused_reason: str | None = None
    retriever_version: str = RETRIEVER_VERSION


def _invoke_chapter_llm(
    *,
    rendered: RenderedPrompt,
    resolved: ResolvedLlm,
    should_abort=None,
    on_delta=None,
) -> LlmResult:
    """纯 HTTP 调用，可供线程池并行；不触碰主线程 DB Session。"""
    from app.integrations.llm.structured_chat import chat_structured_stream

    # 章节正文为自由 Markdown：关 thinking，不开 JSON
    return chat_structured_stream(
        messages=list(rendered.messages),
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        protocol=resolved.protocol,
        temperature=rendered.temperature,
        max_tokens=rendered.max_tokens,
        on_delta=on_delta,
        should_abort=should_abort,
        want_json=False,
        disable_thinking=True,
    )


def _record_chapter_invoke_failure(db: Session, prepared: _ChapterPrepared) -> None:
    actor = db.get(User, prepared.user_id)
    record_usage(
        db,
        user_id=prepared.user_id,
        username=actor.username if actor else None,
        project_id=prepared.project_id,
        job_id=prepared.job_id,
        provider=prepared.resolved.model_ref,
        model=prepared.resolved.model_id,
        operation=prepared.operation,
        status="failed",
        error_code="llm_error",
        prompt_key=prepared.rendered.key,
        prompt_version=prepared.rendered.version,
        rendered_prompt_hash=prepared.rendered.prompt_hash,
        input_chars=prepared.rendered.input_chars,
        requested_max_tokens=prepared.rendered.max_tokens,
        context_truncated=prepared.rendered.context_truncated,
        industry_profile=prepared.rendered.industry_profile_version,
    )


def _finalize_chapter_generation(
    db: Session,
    prepared: _ChapterPrepared,
    llm_out: LlmResult,
) -> ChapterGenerateResult:
    rendered = prepared.rendered
    resolved = prepared.resolved

    # finish_reason=length / incomplete_stream 不得发布；用量记失败
    finish = (llm_out.finish_reason or "").strip().lower()
    if finish in ("length", "incomplete_stream"):
        _record_chapter_usage(
            db, prepared, llm_out, status="failed", error_code="finish_length"
        )
        raise LlmError(
            "模型输出不完整（finish_reason="
            f"{llm_out.finish_reason}），正文未发布"
        )

    content = llm_out.content or ""
    repair_count = 0
    repair_metrics: dict = {}
    chapter_score_cov = _chapter_score_coverage(content, prepared.score_names)
    quality = _chapter_quality_flags(
        content,
        prepared.node_title,
        prepared.target_words,
        write_meta=prepared.write_meta,
        finish_reason=llm_out.finish_reason,
        prior_content=prepared.prior_text if prepared.rewrite else None,
        rewrite=prepared.rewrite,
        fact_allowlist=prepared.fact_allowlist,
        repair_count=repair_count,
        score_coverage=chapter_score_cov,
    )
    # 仅可修复问题时尝试一次定向修复
    if quality.get("status") == "failed":
        from app.domains.chapters.validators import ChapterMarkdownValidation

        probe = ChapterMarkdownValidation(
            status=quality.get("status") or "failed",
            flags=list(quality.get("flags") or []),
            repair_count=repair_count,
        )
        if is_repairable_only(probe):
            try:
                _lo, _hi, hard_cap = target_char_bounds(int(prepared.target_words or 0))
                repair_out = _attempt_markdown_repair(
                    resolved=resolved,
                    content=content,
                    flags=list(quality.get("flags") or []),
                    node_title=prepared.node_title,
                    max_tokens=rendered.max_tokens,
                    target_words=int(prepared.target_words or 0),
                    hard_max_chars=hard_cap,
                )
                content = (repair_out.content or "").strip()
                repair_count = 1
                _record_chapter_usage(
                    db,
                    prepared,
                    repair_out,
                    status="succeeded",
                    operation="repair_chapter",
                )
                repair_metrics = {
                    "repair_prompt_tokens": repair_out.usage.prompt_tokens,
                    "repair_completion_tokens": repair_out.usage.completion_tokens,
                    "repair_total_tokens": repair_out.usage.total_tokens,
                    "repair_duration_ms": repair_out.duration_ms,
                }
                chapter_score_cov = _chapter_score_coverage(content, prepared.score_names)
                quality = _chapter_quality_flags(
                    content,
                    prepared.node_title,
                    prepared.target_words,
                    write_meta=prepared.write_meta,
                    finish_reason=None,
                    prior_content=prepared.prior_text if prepared.rewrite else None,
                    rewrite=prepared.rewrite,
                    fact_allowlist=prepared.fact_allowlist,
                    repair_count=repair_count,
                    score_coverage=chapter_score_cov,
                )
            except LlmError:
                _record_chapter_usage(
                    db, prepared, llm_out, status="failed", error_code="repair_failed"
                )
                raise
            except Exception as exc:  # noqa: BLE001
                _record_chapter_usage(
                    db, prepared, llm_out, status="failed", error_code="repair_failed"
                )
                raise LlmError(f"定向修复失败：{exc}") from exc

    if quality.get("status") == "failed":
        _record_chapter_usage(
            db, prepared, llm_out, status="failed", error_code="quality_failed"
        )
        raise LlmError(
            "正文校验未通过：" + "；".join(quality.get("flags") or ["unknown"])
        )

    _record_chapter_usage(db, prepared, llm_out, status="succeeded")

    metrics = {
        "model_ref": resolved.model_ref,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        "ttft_ms": llm_out.ttft_ms,
        "duration_ms": llm_out.duration_ms,
        "finish_reason": llm_out.finish_reason,
        "retries": llm_out.retries,
        "tokens_per_sec": tokens_per_sec(llm_out.usage.total_tokens, llm_out.duration_ms),
        "est_cost_cny": estimate_cost_cny(
            model=resolved.model_id,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
        ),
        "prompt_tokens": llm_out.usage.prompt_tokens,
        "completion_tokens": llm_out.usage.completion_tokens,
        "total_tokens": llm_out.usage.total_tokens,
        "quality": quality,
        "industry_profile_version": rendered.industry_profile_version,
        "repair_count": repair_count,
        **repair_metrics,
    }
    return ChapterGenerateResult(
        content=content,
        knowledge_hits=prepared.knowledge_hits,
        metrics=metrics,
        fragments=prepared.knowledge_fragments,
        retrieval_mode=prepared.knowledge_retrieval_mode,
        unused_reason=prepared.knowledge_unused_reason
        if not prepared.knowledge_fragments
        else None,
        retriever_version=prepared.retriever_version,
    )


def _generate_chapter_content(
    db: Session,
    *,
    user_id: str,
    project_id: str,
    chapter: Chapter,
    node_title: str,
    model_ref_override: str | None,
    rewrite: bool,
    claim: ExecutionClaim | None = None,
    job_id: str | None = None,
    outline_node_id: str | None = None,
    node_path: str | None = None,
    nodes_map: dict[str, OutlineNode] | None = None,
    shared_resolved: ResolvedLlm | None = None,
    shared_parse_ctx: str | None = None,
    shared_plan_ctx: str | None = None,
    prompt_version: str | None = None,
    snapshot_biz_type: str | None = None,
    snapshot_biz_subtype: str | None = None,
    snapshot_biz_detail: str | None = None,
    use_snapshot_biz: bool = False,
    should_abort=None,
    rewrite_requirements: str = "",
) -> ChapterGenerateResult:
    prepared = _prepare_chapter_generation(
        db,
        user_id=user_id,
        project_id=project_id,
        chapter=chapter,
        node_title=node_title,
        model_ref_override=model_ref_override,
        rewrite=rewrite,
        job_id=job_id,
        outline_node_id=outline_node_id,
        node_path=node_path,
        nodes_map=nodes_map,
        shared_resolved=shared_resolved,
        shared_parse_ctx=shared_parse_ctx,
        shared_plan_ctx=shared_plan_ctx,
        prompt_version=prompt_version,
        snapshot_biz_type=snapshot_biz_type,
        snapshot_biz_subtype=snapshot_biz_subtype,
        snapshot_biz_detail=snapshot_biz_detail,
        use_snapshot_biz=use_snapshot_biz,
        rewrite_requirements=rewrite_requirements,
    )
    last_commit_len = 0
    last_commit_at = time.monotonic()

    def _commit_partial(accumulated: str) -> None:
        """串行路径流式只推 SSE；正式 content_md 仅在成功后由调用方写入。"""
        nonlocal last_commit_len, last_commit_at
        now = time.monotonic()
        grew = len(accumulated) - last_commit_len
        if grew < STREAM_COMMIT_MIN_CHARS and (now - last_commit_at) < STREAM_COMMIT_MIN_SEC:
            return
        last_commit_len = len(accumulated)
        last_commit_at = now
        if job_id and claim is not None:
            job_row = db.get(Job, job_id)
            if job_row is not None:
                tail = accumulated[-1200:] if len(accumulated) > 1200 else accumulated
                publish_job_progress(
                    db,
                    job_row,
                    {
                        "stream": prepared.operation,
                        "chapter_id": prepared.chapter_id,
                        "chars": len(accumulated),
                        "stream_text": tail,
                    },
                    claim=claim,
                )

    abort_fn = should_abort
    if abort_fn is None and job_id:
        abort_fn = _make_job_id_abort(job_id)

    try:
        llm_out = _invoke_chapter_llm(
            rendered=prepared.rendered,
            resolved=prepared.resolved,
            on_delta=_commit_partial,
            should_abort=abort_fn,
        )
    except LlmCancelled as exc:
        _record_chapter_invoke_failure(db, prepared)
        raise ChapterJobError(USER_CANCEL_MESSAGE) from exc
    except LlmError:
        _record_chapter_invoke_failure(db, prepared)
        raise
    return _finalize_chapter_generation(db, prepared, llm_out)
