"""解析域 LLM 调用薄封装：RenderedPrompt → chat → finish_reason 门禁 → DTO 校验。

可选一次 JSON 语法/结构修复；语义缺项不交给修复器。
"""

from __future__ import annotations

import json
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.json_util import (
    extract_and_validate_object,
    reject_if_finish_length,
)
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.parse import (
    compact_schema_for_repair,
    render_json_syntax_repair,
)

T = TypeVar("T", bound=BaseModel)


def chat_rendered(
    *,
    resolved: Any,
    rendered: RenderedPrompt,
    timeout_sec: float = 90.0,
    use_json_object_format: bool = True,
    disable_thinking: bool = True,
) -> LlmResult:
    """按 RenderedPrompt 发起 chat；默认 json_object + 关闭 thinking。

    结构化抽取/规划等任务必须关 thinking，否则 V4 默认推理会耗尽正文预算。
    """
    from app.integrations.llm.openai_compat import THINKING_DISABLED

    kwargs: dict[str, Any] = {
        "messages": list(rendered.messages),
        "model": resolved.model_id,
        "base_url": resolved.base_url,
        "api_key": resolved.api_key,
        "temperature": rendered.temperature,
        "max_tokens": rendered.max_tokens,
        "timeout_sec": timeout_sec,
    }
    if use_json_object_format:
        kwargs["response_format"] = {"type": "json_object"}
    if disable_thinking:
        kwargs["thinking"] = THINKING_DISABLED

    def _call(payload: dict[str, Any]) -> LlmResult:
        return openai_compat.chat(**payload)

    try:
        return _call(kwargs)
    except LlmError as exc:
        msg = (exc.message or "").lower()
        # 网关不支持 thinking / response_format：逐项剥掉后重试
        stripped = dict(kwargs)
        changed = False
        if "thinking" in stripped and ("thinking" in msg or "400" in msg):
            stripped.pop("thinking", None)
            changed = True
        if use_json_object_format and "response_format" in stripped and (
            "response_format" in msg or "400" in msg or "json" in msg
        ):
            stripped.pop("response_format", None)
            changed = True
        if changed:
            try:
                return _call(stripped)
            except LlmError:
                # 再试：两者都去掉
                stripped.pop("thinking", None)
                stripped.pop("response_format", None)
                if stripped != kwargs:
                    return _call(stripped)
                raise
        raise

def parse_llm_json(
    *,
    resolved: Any,
    rendered: RenderedPrompt,
    model: type[T],
    kind: str,
    timeout_sec: float = 90.0,
    allow_repair: bool = True,
    db: Session | None = None,
    user_id: str | None = None,
    job_id: str | None = None,
    project_id: str | None = None,
) -> tuple[T, LlmResult, RenderedPrompt, str]:
    """返回 (dto, 主调用结果, 主 rendered, validation_status)。

    validation_status: pass | repaired
    finish_reason=length 直接失败；校验失败时至多一次 syntax_repair。
    修复调用单独记 UsageLog（operation=json_syntax_repair），不并入主行。
    """
    llm_out = chat_rendered(
        resolved=resolved, rendered=rendered, timeout_sec=timeout_sec
    )
    reject_if_finish_length(llm_out, kind=kind)
    try:
        dto = extract_and_validate_object(llm_out.content or "", model=model, kind=kind)
        return dto, llm_out, rendered, "pass"
    except LlmError as first_err:
        if not allow_repair:
            raise
        repair_rendered = render_json_syntax_repair(
            invalid_output=llm_out.content or "",
            output_schema=compact_schema_for_repair(model.__name__),
            validation_errors=first_err.message,
            max_tokens=min(rendered.max_tokens, 2200),
        )
        repair_out = chat_rendered(
            resolved=resolved,
            rendered=repair_rendered,
            timeout_sec=min(timeout_sec, 60.0),
        )
        # JSON 修复独立记账，不与主调用 token 合并
        if db is not None:
            try:
                record_parse_usage(
                    db,
                    user_id=user_id,
                    resolved=resolved,
                    rendered=repair_rendered,
                    llm_out=repair_out,
                    operation="json_syntax_repair",
                    status="succeeded",
                    job_id=job_id,
                    project_id=project_id,
                    validation_status="repaired",
                )
            except Exception:  # noqa: BLE001
                pass
        reject_if_finish_length(repair_out, kind=f"{kind}修复")
        dto = extract_and_validate_object(
            repair_out.content or "", model=model, kind=kind
        )
        # 主结果仍返回原始主调用用量；业务侧另有 repair 行
        return dto, llm_out, rendered, "repaired"


def record_parse_usage(
    db: Session,
    *,
    user_id: str | None,
    resolved: Any,
    rendered: RenderedPrompt,
    llm_out: LlmResult,
    operation: str,
    status: str,
    job_id: str | None = None,
    project_id: str | None = None,
    error_code: str | None = None,
    validation_status: str | None = None,
    industry_profile: str | None = None,
) -> None:
    actor = db.get(User, user_id) if user_id else None
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job_id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens if llm_out else 0,
        completion_tokens=llm_out.usage.completion_tokens if llm_out else 0,
        total_tokens=llm_out.usage.total_tokens if llm_out else 0,
        status=status,
        error_code=error_code,
        duration_ms=int(llm_out.duration_ms) if llm_out and llm_out.duration_ms else None,
        ttft_ms=int(llm_out.ttft_ms) if llm_out and llm_out.ttft_ms else None,
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        industry_profile=industry_profile or rendered.industry_profile_version,
        input_chars=rendered.input_chars,
        output_chars=len(llm_out.content or "") if llm_out else None,
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason if llm_out else None,
        validation_status=validation_status,
        context_truncated=rendered.context_truncated,
        retries=llm_out.retries if llm_out else 0,
    )


def dto_to_json_text(dto: BaseModel) -> str:
    return json.dumps(dto.model_dump(mode="json"), ensure_ascii=False)
