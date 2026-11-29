"""评分抽取：单块 LLM 调用与成败落账。"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.llm_call import parse_llm_json, record_parse_usage
from app.domains.parse.llm_schemas import ScoreExtractLlmOutput
from app.integrations.llm import openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import LlmResult, LlmUsage
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.parse import render_score_extract, score_max_tokens_for_excerpt

logger = logging.getLogger(__name__)


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _invoke_score_chunk(
    *,
    resolved: Any,
    rendered: RenderedPrompt,
) -> tuple[list[Any], list[Any], LlmResult, str]:
    """纯 HTTP + DTO 校验；不触碰调用方 Session / 不写 Usage。"""
    dto, llm_out, _, vstat = parse_llm_json(
        resolved=resolved,
        rendered=rendered,
        model=ScoreExtractLlmOutput,
        kind="评分",
        timeout_sec=90.0,
        db=None,
    )
    scores_raw = [item.model_dump(mode="json") for item in dto.scores]
    veto_raw = [item.model_dump(mode="json") for item in dto.veto]
    return scores_raw, veto_raw, llm_out, vstat


def _chat_extract_chunk(
    *,
    resolved: Any,
    excerpt: str,
    chunk_index: int,
    chunk_total: int,
    db: Session | None = None,  # noqa: ARG001 — 兼容旧调用；用量由主路径记录
    user_id: str | None = None,  # noqa: ARG001
    job_id: str | None = None,  # noqa: ARG001
    project_id: str | None = None,  # noqa: ARG001
) -> tuple[list[Any], list[Any], LlmResult, Any, str]:
    rendered = render_score_extract(
        score_excerpt=excerpt,
        chunk_index=chunk_index,
        chunk_total=chunk_total,
        max_tokens=score_max_tokens_for_excerpt(excerpt),
    )
    scores_raw, veto_raw, llm_out, vstat = _invoke_score_chunk(
        resolved=resolved, rendered=rendered
    )
    return scores_raw, veto_raw, llm_out, rendered, vstat


def _record_score_chunk_failure(
    db: Session,
    *,
    user_id: str,
    resolved: Any,
    chunk: str,
    chunk_index: int,
    chunk_total: int,
    job_id: str | None,
    project_id: str | None,
) -> None:
    try:
        fail_rendered = render_score_extract(
            score_excerpt=chunk,
            chunk_index=chunk_index,
            chunk_total=chunk_total,
            max_tokens=score_max_tokens_for_excerpt(chunk),
        )
        record_parse_usage(
            db,
            user_id=user_id,
            resolved=resolved,
            rendered=fail_rendered,
            llm_out=LlmResult(content="", usage=LlmUsage()),
            operation="extract_scores",
            status="failed",
            job_id=job_id,
            project_id=project_id,
            error_code="llm_error",
            validation_status="failed",
        )
    except Exception:  # noqa: BLE001
        pass


def _apply_score_chunk_success(
    db: Session,
    *,
    user_id: str,
    resolved: Any,
    scores_raw: list[Any],
    veto_raw: list[Any],
    llm_out: LlmResult,
    rendered: RenderedPrompt,
    vstat: str,
    job_id: str | None,
    project_id: str | None,
    all_scores_raw: list[Any],
    all_veto_raw: list[Any],
) -> tuple[int, int, int]:
    """主线程合并段结果并记账；返回本段 token 增量。"""
    all_scores_raw.extend(scores_raw)
    all_veto_raw.extend(veto_raw)
    record_parse_usage(
        db,
        user_id=user_id,
        resolved=resolved,
        rendered=rendered,
        llm_out=llm_out,
        operation="extract_scores",
        status="succeeded",
        job_id=job_id,
        project_id=project_id,
        validation_status=vstat,
    )
    return (
        llm_out.usage.prompt_tokens,
        llm_out.usage.completion_tokens,
        llm_out.usage.total_tokens,
    )
