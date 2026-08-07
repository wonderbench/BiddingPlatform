"""规划 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.plan.repository import PlanRepository
from app.domains.plan.truncate import PLAN_CHAR_LIMIT, truncate_plan_markdown
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError

logger = logging.getLogger(__name__)

# 流式过程中增量落库阈值（与写章同量级，便于前端轮询预览）
_STREAM_COMMIT_MIN_CHARS = 400
_STREAM_COMMIT_MIN_SEC = 1.0


class PlanJobError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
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

    # 先占位落库，便于生成中前端轮询预览
    repo = PlanRepository(db)
    row = WritingPlan(
        project_id=project_id,
        content_md="",
        meta_json=json.dumps({"generating": True}, ensure_ascii=False),
        model_ref=resolved.model_ref,
        confirmed=False,
    )
    repo.upsert(row)
    db.commit()

    context = build_parse_context(db, project_id)
    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标技术方案顾问。根据招标解析信息，输出一份简洁可执行的中文「写作规划」Markdown，"
                "包含总体目标、章节思路、评分响应要点与篇幅建议。"
                f"全文控制在约 {PLAN_CHAR_LIMIT - 200} 字以内，结构完整、可直接指导后续目录与正文。"
                "若上下文含「目录依据」，章节思路须优先对齐该依据，勿抛开另起炉灶。"
                "不要编造与招文矛盾的硬性指标。"
            ),
        ),
        ChatMessage(
            role="user",
            content=f"请生成写作规划：\n\n{context}",
        ),
    ]

    last_commit_len = 0
    last_commit_at = time.monotonic()

    def _commit_partial(accumulated: str) -> None:
        nonlocal last_commit_len, last_commit_at
        now = time.monotonic()
        grew = len(accumulated) - last_commit_len
        if grew < _STREAM_COMMIT_MIN_CHARS and (now - last_commit_at) < _STREAM_COMMIT_MIN_SEC:
            return
        current = db.get(WritingPlan, project_id)
        if current is None:
            return
        current.content_md = accumulated
        current.meta_json = json.dumps({"generating": True}, ensure_ascii=False)
        db.commit()
        last_commit_len = len(accumulated)
        last_commit_at = now

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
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
        )
        # 保留已落库片段，去掉 generating 标记
        failed = db.get(WritingPlan, project_id)
        if failed is not None:
            failed.meta_json = json.dumps({"generating": False, "failed": True}, ensure_ascii=False)
            db.commit()
        raise PlanJobError(exc.message) from exc

    content, truncated = truncate_plan_markdown(content)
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
    )

    final = db.get(WritingPlan, project_id) or WritingPlan(project_id=project_id)
    final.content_md = content
    final.model_ref = resolved.model_ref
    final.confirmed = False
    final.meta_json = json.dumps(
        {"generating": False, "truncated": truncated, "char_limit": PLAN_CHAR_LIMIT},
        ensure_ascii=False,
    )
    repo.upsert(final)
    db.commit()

    return {
        "project_id": project_id,
        "chars": len(content),
        "model_ref": resolved.model_ref,
        "truncated": truncated,
    }
