"""规划 Job 处理器。"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.plan.repository import PlanRepository
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError

logger = logging.getLogger(__name__)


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

    context = build_parse_context(db, project_id)
    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标技术方案顾问。根据招标解析信息，输出一份简洁可执行的中文「写作规划」Markdown，"
                "包含总体目标、章节思路、评分响应要点与篇幅建议。"
                "若上下文含「目录依据」，章节思路须优先对齐该依据，勿抛开另起炉灶。"
                "不要编造与招文矛盾的硬性指标。"
            ),
        ),
        ChatMessage(
            role="user",
            content=f"请生成写作规划：\n\n{context}",
        ),
    ]

    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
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
        raise PlanJobError(exc.message) from exc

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

    repo = PlanRepository(db)
    row = WritingPlan(
        project_id=project_id,
        content_md=content,
        meta_json=None,
        model_ref=resolved.model_ref,
        confirmed=False,
    )
    repo.upsert(row)
    db.commit()

    return {"project_id": project_id, "chars": len(content), "model_ref": resolved.model_ref}
