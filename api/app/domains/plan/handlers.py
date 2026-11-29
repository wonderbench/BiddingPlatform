"""规划 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.plan.prompt_inputs import build_plan_prompt_inputs
from app.domains.plan.models import WritingPlan
from app.domains.plan.repository import PlanRepository
from app.domains.plan.sections import (
    parse_plan_sections,
    project_title_from_meta,
    render_plan_sections_md,
)
from app.domains.plan.truncate import PLAN_SAFETY_LIMIT, truncate_plan_markdown
from app.domains.plan.validators import validate_plan_markdown
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts import get_prompt, render_plan_generate, resolve_job_prompt_snapshot
from app.domains.chapters.validators import collect_fact_allowlist
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.integrations.llm.base import LlmError
from app.integrations.llm.prompts.base import PromptVersionUnavailableError

logger = logging.getLogger(__name__)

# 流式增量落库：首包即写；其后按字数/时间节流
_STREAM_COMMIT_MIN_CHARS = 120
_STREAM_COMMIT_MIN_SEC = 0.35


def _merge_meta(raw: str | None, **patch: object) -> str:
    data: dict = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError:
            pass
    data.update(patch)
    return json.dumps(data, ensure_ascii=False)


def _mark_generation_failed(
    db: Session,
    project_id: str,
    *,
    fail_reason: str,
    draft_raw: str | None = None,
    clear_progress: bool = True,
    commit: bool = True,
) -> None:
    """失败落库：恢复正式稿，保留 draft_raw，清除进度占位符。

    commit=False 供取消 finalizer 在置 cancelled 的同一事务内调用。
    """
    import hashlib

    row = db.get(WritingPlan, project_id)
    if row is None:
        return
    meta: dict = {}
    try:
        parsed = json.loads(row.meta_json or "{}")
        if isinstance(parsed, dict):
            meta = parsed
    except json.JSONDecodeError:
        meta = {}
    prior = meta.get("prior_content_md")
    if isinstance(prior, str):
        row.content_md = prior
    meta.pop("prior_content_md", None)
    if clear_progress:
        meta.pop("progress_message", None)
    # 进度文案不得冒充草稿
    progress = str(meta.get("progress_message") or "")
    cur_draft = meta.get("draft_md")
    if isinstance(cur_draft, str) and cur_draft.strip() in (
        progress.strip(),
        "正在生成规划结构…",
        "（正在生成结构化规划章节…）",
    ):
        meta.pop("draft_md", None)
    raw = (draft_raw or "").strip()
    if raw:
        preview = raw[:200_000]
        meta["draft_raw"] = preview
        meta["draft_md"] = preview
        # hash 与实际 preview 一致，避免截断前后不一致绕过
        meta["draft_content_hash"] = hashlib.sha256(preview.encode("utf-8")).hexdigest()
        meta["draft_revision"] = int(meta.get("draft_revision") or 0) + 1
        meta["unpublished_draft"] = True
    else:
        # draft_md-only：仍写入 hash，防止无 draft_raw 时原样正式化
        draft_only = meta.get("draft_md")
        if isinstance(draft_only, str) and draft_only.strip():
            preview = draft_only.strip()[:200_000]
            meta["draft_md"] = preview
            meta["draft_content_hash"] = hashlib.sha256(preview.encode("utf-8")).hexdigest()
            meta["draft_revision"] = int(meta.get("draft_revision") or 0) + 1
            meta["unpublished_draft"] = True
        else:
            meta["unpublished_draft"] = False
    meta["generating"] = False
    meta["failed"] = True
    meta["fail_reason"] = fail_reason
    row.meta_json = json.dumps(meta, ensure_ascii=False)
    if commit:
        db.commit()


class PlanJobError(Exception):
    """规划 Job 业务失败。retryable=False 表示确定性错误（如 finish_length），勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def handle_gen_plan(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="plan_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise PlanJobError("Job 缺少 project_id")
    if not user_id:
        raise PlanJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    model_ref_override = payload.get("model_ref")

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.plan_model_ref if defaults else None

    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        # 模型未配置 / 不可用属确定性错误：清掉「生成中」并直接失败，用户可手工编写保存
        _mark_generation_failed(db, project_id, fail_reason="model_config")
        raise PlanJobError(
            f"{exc.message}。请到「AI 设置」配置规划模型，或直接手工编写规划后保存",
            retryable=False,
        ) from exc

    # 先占位已由 PlanService.generate 完成；此处确保 Worker 侧仍有 generating 行
    repo = PlanRepository(db)
    existing = db.get(WritingPlan, project_id)
    expected_revision = int(getattr(existing, "revision", 1) or 1) if existing else 1
    if existing is None:
        existing = WritingPlan(
            project_id=project_id,
            content_md="",
            meta_json=json.dumps({"generating": True}, ensure_ascii=False),
            model_ref=resolved.model_ref,
            confirmed=False,
        )
        repo.upsert(existing)
        db.commit()
    else:
        existing.model_ref = resolved.model_ref
        # 保留正式稿与 prior；流式过程写入 draft 预览字段，成功后再发布
        prior = ""
        try:
            meta0 = json.loads(existing.meta_json or "{}")
            if isinstance(meta0, dict) and isinstance(meta0.get("prior_content_md"), str):
                prior = meta0["prior_content_md"]
        except json.JSONDecodeError:
            prior = ""
        if not prior:
            prior = existing.content_md or ""
        existing.meta_json = _merge_meta(
            existing.meta_json,
            generating=True,
            failed=False,
            prior_content_md=prior,
            draft_md="",
        )
        existing.confirmed = False
        db.commit()

    try:
        snapshot = resolve_job_prompt_snapshot(payload, "plan.generate")
    except PromptVersionUnavailableError as exc:
        _mark_generation_failed(db, project_id, fail_reason="prompt_unavailable")
        raise PlanJobError(exc.message, retryable=False) from exc

    inputs = build_plan_prompt_inputs(db, project_id)
    # Worker 使用快照中的行业字段；无快照时才回退当前项目类别
    if snapshot.resolved_at_execution:
        biz_type = inputs.biz.biz_type
        biz_subtype = inputs.biz.biz_subtype
        biz_detail = inputs.biz.biz_detail
    else:
        biz_type = snapshot.biz_type if snapshot.biz_type is not None else inputs.biz.biz_type
        biz_subtype = (
            snapshot.biz_subtype if snapshot.biz_subtype is not None else inputs.biz.biz_subtype
        )
        biz_detail = (
            snapshot.biz_detail if snapshot.biz_detail is not None else inputs.biz.biz_detail
        )

    rendered = render_plan_generate(
        project_meta=inputs.project_meta,
        hard_facts=inputs.hard_facts,
        catalog_basis=inputs.catalog_basis,
        score_index=inputs.score_index,
        priority_score_details=inputs.priority_score_details,
        overview=inputs.overview,
        tender_excerpt=inputs.tender_excerpt,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        version=snapshot.version,
    )
    if inputs.context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    messages = list(rendered.messages)
    use_json = get_prompt(rendered.key, rendered.version).output_kind == "json"
    plan_sections_meta: list[dict] | None = None

    last_commit_len = 0
    last_commit_at = 0.0  # 迫使首包立刻落库

    def _commit_partial(accumulated: str) -> None:
        nonlocal last_commit_len, last_commit_at
        if not accumulated:
            return
        now = time.monotonic()
        grew = len(accumulated) - last_commit_len
        first = last_commit_len == 0
        if (
            not first
            and grew < _STREAM_COMMIT_MIN_CHARS
            and (now - last_commit_at) < _STREAM_COMMIT_MIN_SEC
        ):
            return
        current = db.get(WritingPlan, project_id)
        if current is None:
            return
        # 流式只写 draft_md，正式 content_md 保持不变直至成功发布
        current.meta_json = _merge_meta(
            current.meta_json, generating=True, draft_md=accumulated
        )
        db.commit()
        last_commit_len = len(accumulated)
        last_commit_at = now

    try:
        if use_json:
            # 进度与草稿分离：进度不进 draft_md
            progress = db.get(WritingPlan, project_id)
            if progress is not None:
                progress.meta_json = _merge_meta(
                    progress.meta_json,
                    generating=True,
                    progress_message="正在生成规划结构…",
                    draft_md=None,
                )
                db.commit()
            from app.integrations.llm.structured_chat import chat_structured

            llm_out = chat_structured(
                messages=messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                temperature=rendered.temperature,
                max_tokens=rendered.max_tokens,
                want_json=True,
                disable_thinking=True,
            )
        else:
            from app.integrations.llm.structured_chat import chat_structured_stream

            # 自由 Markdown：关 thinking，不开 JSON Output
            llm_out = chat_structured_stream(
                messages=messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                temperature=rendered.temperature,
                max_tokens=rendered.max_tokens,
                on_delta=_commit_partial,
                want_json=False,
                disable_thinking=True,
            )
        content = llm_out.content or ""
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
            operation="gen_plan",
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
            context_truncated=rendered.context_truncated,
        )
        _mark_generation_failed(db, project_id, fail_reason="llm_error")
        raise PlanJobError(exc.message) from exc

    # 正式发布前：取消与租约 fencing
    db.refresh(job)
    if job.cancel_requested:
        _mark_generation_failed(db, project_id, fail_reason="cancelled")
        raise PlanJobError("用户取消")
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        db.rollback()
        raise PlanJobError(exc.message) from exc

    final_pre = db.get(WritingPlan, project_id)
    if final_pre is not None and int(getattr(final_pre, "revision", 1) or 1) != expected_revision:
        raise PlanJobError("规划稿版本已变更，已取消发布")

    def _usage_failed(*, error_code: str, validation_status: str = "failed") -> None:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="gen_plan",
            status="failed",
            error_code=error_code,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            context_truncated=rendered.context_truncated,
            validation_status=validation_status,
            duration_ms=llm_out.duration_ms,
            ttft_ms=llm_out.ttft_ms,
            retries=llm_out.retries,
        )

    # finish_reason=length 不得发布；保留原始输出到 draft_raw
    if (llm_out.finish_reason or "").strip().lower() == "length":
        _mark_generation_failed(
            db,
            project_id,
            fail_reason="finish_reason=length",
            draft_raw=content,
        )
        _usage_failed(error_code="finish_length")
        raise PlanJobError(
            "规划因输出长度截断不完整，不予发布",
            retryable=False,
        )

    if use_json:
        try:
            sections = parse_plan_sections(content)
            content = render_plan_sections_md(
                sections,
                project_title=project_title_from_meta(inputs.project_meta),
            )
            plan_sections_meta = [s.to_dict() for s in sections]
        except LlmError as exc:
            msg = exc.message or ""
            # 区分 JSON/结构失败与篇幅校正/渲染失败，便于前端提示与排障
            fail_reason = (
                "sections_length_failed"
                if ("渲染长度" in msg or "正文合计" in msg)
                else "sections_parse_failed"
            )
            _mark_generation_failed(
                db,
                project_id,
                fail_reason=fail_reason,
                draft_raw=llm_out.content,
            )
            _usage_failed(error_code=fail_reason)
            raise PlanJobError(exc.message, retryable=False) from exc

    content, truncated = truncate_plan_markdown(content)
    fact_allowlist = collect_fact_allowlist(
        inputs.hard_facts,
        inputs.overview,
        inputs.tender_excerpt,
        inputs.score_index,
        inputs.priority_score_details,
        inputs.catalog_basis,
    )
    validation = validate_plan_markdown(
        content,
        finish_reason=llm_out.finish_reason,
        require_length=False,
        fact_allowlist=fact_allowlist,
    )
    # 校验失败不得发布正式稿
    if not validation.ok:
        _mark_generation_failed(
            db,
            project_id,
            fail_reason="plan_validation_failed",
            draft_raw=content,
        )
        _usage_failed(error_code="plan_validation_failed")
        raise PlanJobError(
            "规划结构校验未通过，不予发布：" + "；".join(validation.errors[:3]),
            retryable=False,
        )

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="gen_plan",
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        duration_ms=llm_out.duration_ms,
        ttft_ms=llm_out.ttft_ms,
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(content or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        retries=llm_out.retries,
        validation_status="pass",
    )

    final = db.get(WritingPlan, project_id) or WritingPlan(project_id=project_id)
    final.content_md = content
    final.model_ref = resolved.model_ref
    final.confirmed = False
    final.revision = int(getattr(final, "revision", 1) or 1) + 1
    meta_patch: dict = {
        "generating": False,
        "truncated": truncated,
        "safety_limit": PLAN_SAFETY_LIMIT,
        "failed": False,
        "draft_md": None,
        "draft_raw": None,
        "progress_message": None,
        "prior_content_md": None,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        "plan_chars": validation.char_count,
        "plan_validation_ok": True,
    }
    if plan_sections_meta is not None:
        meta_patch["sections"] = plan_sections_meta
    final.meta_json = _merge_meta(final.meta_json, **meta_patch)
    # _merge_meta 会写入 null 键；显式去掉恢复字段
    try:
        cleaned = json.loads(final.meta_json or "{}")
        if isinstance(cleaned, dict):
            cleaned.pop("draft_md", None)
            cleaned.pop("draft_raw", None)
            cleaned.pop("progress_message", None)
            cleaned.pop("prior_content_md", None)
            cleaned.pop("fail_reason", None)
            cleaned.pop("unpublished_draft", None)
            if plan_sections_meta is None:
                cleaned.pop("sections", None)
            final.meta_json = json.dumps(cleaned, ensure_ascii=False)
    except json.JSONDecodeError:
        pass
    repo.upsert(final)
    from app.domains.jobs.fencing import write_publication_receipt

    write_publication_receipt(
        job,
        claim,
        phase="plan_committed",
        extra={
            "project_id": project_id,
            "chars": len(content),
            "model_ref": resolved.model_ref,
            "truncated": truncated,
            "prompt_key": rendered.key,
            "prompt_version": rendered.version,
        },
    )
    db.commit()

    return {
        "project_id": project_id,
        "chars": len(content),
        "model_ref": resolved.model_ref,
        "truncated": truncated,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "formal_published": True,
        "publish_phase": "plan_committed",
        **(
            {"resolved_at_execution": True}
            if snapshot.resolved_at_execution
            else {}
        ),
    }
