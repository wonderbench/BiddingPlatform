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
from app.integrations.llm import openai_compat
from app.integrations.llm.prompts import get_prompt, render_plan_generate, resolve_job_prompt_snapshot
from app.domains.chapters.validators import collect_fact_allowlist
from app.domains.jobs.fencing import LeaseLostError, assert_can_publish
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


class PlanJobError(Exception):
    """规划 Job 业务失败。retryable=False 表示确定性错误（如 finish_length），勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def handle_gen_plan(db: Session, job: Job) -> dict:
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
        raise PlanJobError(exc.message) from exc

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
        raise PlanJobError(exc.message) from exc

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
            # 非流式 JSON：仍保持 generating，写一次短进度到 draft
            progress = db.get(WritingPlan, project_id)
            if progress is not None:
                progress.meta_json = _merge_meta(
                    progress.meta_json,
                    generating=True,
                    draft_md="正在生成规划结构…",
                )
                db.commit()
            llm_out = openai_compat.chat(
                messages=messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                temperature=rendered.temperature,
                max_tokens=rendered.max_tokens,
            )
        else:
            llm_out = openai_compat.chat_stream(
                messages=messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                temperature=rendered.temperature,
                max_tokens=rendered.max_tokens,
                on_delta=_commit_partial,
            )
        content = llm_out.content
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
        # 失败：恢复正式稿，清除 draft
        failed = db.get(WritingPlan, project_id)
        if failed is not None:
            meta = {}
            try:
                parsed = json.loads(failed.meta_json or "{}")
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = {}
            prior = meta.get("prior_content_md")
            if isinstance(prior, str):
                failed.content_md = prior
            meta.pop("draft_md", None)
            meta.pop("prior_content_md", None)
            meta["generating"] = False
            meta["failed"] = True
            failed.meta_json = json.dumps(meta, ensure_ascii=False)
            db.commit()
        raise PlanJobError(exc.message) from exc

    # 正式发布前：取消与租约 fencing
    db.refresh(job)
    if job.cancel_requested:
        failed = db.get(WritingPlan, project_id)
        if failed is not None:
            meta = {}
            try:
                parsed = json.loads(failed.meta_json or "{}")
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = {}
            prior = meta.get("prior_content_md")
            if isinstance(prior, str):
                failed.content_md = prior
            meta.pop("draft_md", None)
            meta.pop("prior_content_md", None)
            meta["generating"] = False
            meta["failed"] = True
            failed.meta_json = json.dumps(meta, ensure_ascii=False)
            db.commit()
        raise PlanJobError("用户取消")
    try:
        assert_can_publish(db, job, claim_generation=int(job.claim_generation or 0))
    except LeaseLostError as exc:
        raise PlanJobError(exc.message) from exc

    final_pre = db.get(WritingPlan, project_id)
    if final_pre is not None and int(getattr(final_pre, "revision", 1) or 1) != expected_revision:
        raise PlanJobError("规划稿版本已变更，已取消发布")

    # finish_reason=length 不得发布；保留未发布草稿供检查，且不可原样重试
    if (llm_out.finish_reason or "").strip().lower() == "length":
        failed = db.get(WritingPlan, project_id)
        if failed is not None:
            meta = {}
            try:
                parsed = json.loads(failed.meta_json or "{}")
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = {}
            prior = meta.get("prior_content_md")
            if isinstance(prior, str):
                failed.content_md = prior
            # 保留 draft_md 作为未发布草稿；清除 generating / prior
            if content.strip():
                meta["draft_md"] = content
            meta.pop("prior_content_md", None)
            meta["generating"] = False
            meta["failed"] = True
            meta["fail_reason"] = "finish_reason=length"
            meta["unpublished_draft"] = True
            failed.meta_json = json.dumps(meta, ensure_ascii=False)
            db.commit()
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
            error_code="finish_length",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            context_truncated=rendered.context_truncated,
            validation_status="failed",
        )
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
            failed = db.get(WritingPlan, project_id)
            if failed is not None:
                meta = {}
                try:
                    parsed = json.loads(failed.meta_json or "{}")
                    if isinstance(parsed, dict):
                        meta = parsed
                except json.JSONDecodeError:
                    meta = {}
                prior = meta.get("prior_content_md")
                if isinstance(prior, str):
                    failed.content_md = prior
                if (llm_out.content or "").strip():
                    meta["draft_md"] = llm_out.content
                meta.pop("prior_content_md", None)
                meta["generating"] = False
                meta["failed"] = True
                meta["fail_reason"] = "sections_parse_failed"
                failed.meta_json = json.dumps(meta, ensure_ascii=False)
                db.commit()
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
        "prior_content_md": None,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        "plan_chars": validation.char_count,
        "plan_validation_ok": validation.ok,
    }
    if plan_sections_meta is not None:
        meta_patch["sections"] = plan_sections_meta
    final.meta_json = _merge_meta(final.meta_json, **meta_patch)
    # _merge_meta 会写入 null 键；显式去掉恢复字段
    try:
        cleaned = json.loads(final.meta_json or "{}")
        if isinstance(cleaned, dict):
            cleaned.pop("draft_md", None)
            cleaned.pop("prior_content_md", None)
            cleaned.pop("fail_reason", None)
            cleaned.pop("unpublished_draft", None)
            if plan_sections_meta is None:
                cleaned.pop("sections", None)
            final.meta_json = json.dumps(cleaned, ensure_ascii=False)
    except json.JSONDecodeError:
        pass
    repo.upsert(final)
    db.commit()

    return {
        "project_id": project_id,
        "chars": len(content),
        "model_ref": resolved.model_ref,
        "truncated": truncated,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        **(
            {"resolved_at_execution": True}
            if snapshot.resolved_at_execution
            else {}
        ),
    }
