"""目录树生成的辅助：规划读取、方向行、解析校验与发布。"""

from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy.orm import Session
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.plan.models import WritingPlan
from app.domains.outline.llm_schemas import OutlineLlmOutput
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.stream_peek import peek_preview_items
from app.domains.outline.tree import (
    nodes_from_llm_items,
    nodes_from_llm_text,
    nodes_from_outline_dto,
)
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import LlmError, LlmResult
from app.integrations.llm.json_util import extract_and_validate_object
from app.integrations.llm.prompts import RenderedPrompt
from app.integrations.llm.structured_chat import chat_structured_stream

from app.domains.outline.handlers.common import _raise_if_cancelled, OutlineJobError
from app.domains.outline.handlers.drafts import _DraftDirection


def _invoke_outline_batch_llm(
    *,
    rendered: RenderedPrompt,
    resolved,
    should_abort=None,
) -> LlmResult:
    """目录分批纯 HTTP；线程池并行时不触碰主线程 Session。"""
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


def _load_plan_catalog(
    db: Session, project_id: str
) -> tuple[str, str | None, int | None, list[str] | None]:
    """读取写作规划正文与分章元数据：(plan_text, catalog_style, catalog_level, catalog_chapters)。"""
    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划，请结合招文自拟目录。）"
    catalog_style: str | None = None
    catalog_level: int | None = None
    catalog_chapters: list[str] | None = None
    if plan and plan.meta_json:
        try:
            meta = json.loads(plan.meta_json)
            if isinstance(meta, dict):
                if isinstance(meta.get("catalog_style"), str):
                    catalog_style = meta["catalog_style"]
                if isinstance(meta.get("catalog_level"), int):
                    catalog_level = meta["catalog_level"]
                raw_chapters = meta.get("catalog_chapters")
                if isinstance(raw_chapters, list):
                    titles = [
                        str(x).strip()[:200]
                        for x in raw_chapters[:80]
                        if isinstance(x, str) and str(x).strip()
                    ]
                    catalog_chapters = titles or None
        except json.JSONDecodeError:
            pass
    return plan_text, catalog_style, catalog_level, catalog_chapters


def _collect_direction_rows(
    db: Session,
    repo: OutlineRepository,
    project_id: str,
    draft_directions: list[dict] | None,
) -> list[_DraftDirection]:
    """分批所需的编写方向行：流水线用草稿，独立 Job 读正式表。"""
    if draft_directions is not None:
        return [
            _DraftDirection(
                id=str(d.get("id") or uuid4()),
                sort=int(d.get("sort") or idx),
                title=str(d.get("title") or "").strip(),
                content_md=str(d.get("content_md") or ""),
                chapter_key=(
                    str(d.get("chapter_key")).strip()
                    if d.get("chapter_key")
                    else str(uuid4())
                ),
            )
            for idx, d in enumerate(draft_directions)
            if isinstance(d, dict) and str(d.get("title") or "").strip()
        ]
    else:
        formal_dirs = repo.list_directions(project_id)
        # 历史无 key：落库回填后再作 allowlist，禁止仅内存临时 uuid
        dirty = False
        for d in formal_dirs:
            if not (getattr(d, "chapter_key", None) or "").strip():
                d.chapter_key = str(uuid4())
                dirty = True
        if dirty:
            db.commit()
        return [
            _DraftDirection(
                id=d.id,
                sort=d.sort,
                title=d.title,
                content_md=d.content_md or "",
                chapter_key=d.chapter_key,
            )
            for d in formal_dirs
        ]


def _record_finish_length_failure(
    db: Session,
    job: Job,
    resolved,
    llm_out: LlmResult,
    rendered: RenderedPrompt,
) -> None:
    """finish_length 属确定性失败：先记一条失败计量，再由调用方抛不可重试错误。"""
    actor = db.get(User, job.user_id)
    record_usage(
        db,
        user_id=job.user_id,
        username=actor.username if actor else None,
        project_id=job.project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="gen_outline",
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
        output_chars=len(llm_out.content or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
    )


def _parse_outline_nodes(
    raw: str | None,
    *,
    project_id: str,
    repo: OutlineRepository,
    outline_inputs,
    expected_l1: list[tuple[str, str]],
    use_batches: bool,
    lo: int,
    hi: int,
) -> tuple[list, str]:
    """解析并校验 LLM 目录输出，返回 (nodes, validation_status)。"""
    try:
        dto = extract_and_validate_object(raw or "", model=OutlineLlmOutput, kind="目录")
        dto.assert_score_refs_allowlist(outline_inputs.score_allowlist)
        if expected_l1:
            dto.assert_l1_chapter_keys(expected_l1)
        if len(dto.nodes) > hi:
            dto = dto.trim_to_max_nodes(hi)
        nodes = nodes_from_outline_dto(project_id, dto, repo.dumps_score_refs)
        validation_status = "passed"
    except (LlmError, ValueError) as exc:
        # 有方向 key 协议时禁止历史数组/peek 绕过身份校验
        if expected_l1:
            raise OutlineJobError(str(exc)) from exc
        try:
            nodes = nodes_from_llm_text(project_id, raw or "", repo.dumps_score_refs)
            validation_status = "repaired"
        except LlmError:
            peeked = peek_preview_items(raw or "")
            if not peeked:
                raise OutlineJobError(str(exc)) from exc
            nodes = nodes_from_llm_items(project_id, peeked, repo.dumps_score_refs)
            validation_status = "repaired"
    # 整树校验上下沿；分批已在各批裁深，合并后仅拦上沿，避免稀疏假响应卡死流水线测
    n_nodes = len(nodes)
    if use_batches:
        if n_nodes > hi:
            raise OutlineJobError(
                f"节点数 {n_nodes} 超过预算上限 {hi}",
                retryable=False,
            ) from None
    elif n_nodes < lo or n_nodes > hi:
        raise OutlineJobError(
            f"节点数 {n_nodes} 不在预算 {lo}–{hi} 内",
            retryable=False,
        ) from None
    return nodes, validation_status


def _publish_outline_nodes(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    repo: OutlineRepository,
    project_id: str,
    nodes: list,
) -> None:
    """正式发布前：取消检查与租约 CAS，再整树覆盖。"""
    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
        with db.begin_nested():
            repo.replace_all(project_id, nodes)
        db.commit()
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except Exception:
        db.rollback()
        raise
