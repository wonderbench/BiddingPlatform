"""智能篇幅：LLM 批量为叶子选离散档并写 basis（outline.word_length v2）。"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.progress import merge_job_snapshot
from app.domains.outline.llm_schemas import WordLengthLlmOutput
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.word_length import (
    SMART_SEGMENT_WORD_GEARS,
    clamp_smart_gear,
)
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context_budget import format_score_short_index
from app.domains.plan.prompt_inputs import load_project_biz
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm.base import LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import extract_and_validate_object, reject_if_finish_length
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.outline import render_outline_word_length
from app.integrations.llm.structured_chat import chat_structured

logger = logging.getLogger(__name__)

_BATCH_SIZE = 10
# LLM allowlist 仅开放 ≤3600 档，避免智能路径分配超长单叶
_GEARS_CSV = ", ".join(str(g) for g in SMART_SEGMENT_WORD_GEARS)
_ALLOWED = set(SMART_SEGMENT_WORD_GEARS)


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _leaf_path(node: OutlineNode, by_id: dict[str, OutlineNode]) -> str:
    parts: list[str] = []
    cur: OutlineNode | None = node
    guard = 0
    while cur is not None and guard < 16:
        parts.append(cur.title)
        cur = by_id.get(cur.parent_id) if cur.parent_id else None
        guard += 1
    parts.reverse()
    return " / ".join(parts)


def _score_catalog(db: Session, project_id: str) -> list[dict[str, Any]]:
    row = db.get(ParseResult, project_id)
    if row is None or not row.scores_json:
        return []
    try:
        raw = json.loads(row.scores_json)
    except json.JSONDecodeError:
        return []
    if not isinstance(raw, list):
        return []
    items = normalize_score_items(raw)
    out: list[dict[str, Any]] = []
    for it in items:
        out.append(
            {
                "id": str(it.get("id") or ""),
                "name": str(it.get("name") or ""),
                "points": it.get("points") or 0,
            }
        )
    return [x for x in out if x["id"]]


def _invoke_word_length_llm(*, rendered: RenderedPrompt, resolved: Any) -> LlmResult:
    """纯 HTTP；线程池并行时不触碰主线程 Session。"""
    return chat_structured(
        messages=list(rendered.messages),
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        protocol=resolved.protocol,
        temperature=rendered.temperature,
        max_tokens=rendered.max_tokens,
        want_json=True,
        disable_thinking=True,
    )


def _apply_word_length_batch(
    db: Session,
    job: Job,
    *,
    claim: ExecutionClaim,
    user_id: str,
    project_id: str,
    actor: User | None,
    resolved: Any,
    by_id: dict[str, OutlineNode],
    bi: int,
    total_batches: int,
    rendered: RenderedPrompt,
    llm_out: LlmResult,
    assignments: dict[str, tuple[int, str]],
) -> None:
    """主线程：校验 DTO、记账、合并 snapshot。"""
    reject_if_finish_length(llm_out, kind="篇幅档位")
    dto = extract_and_validate_object(
        llm_out.content or "", model=WordLengthLlmOutput, kind="篇幅档位"
    )
    for item in dto.items:
        nid = item.node_id.strip()
        if nid not in by_id:
            continue
        if item.gear not in _ALLOWED:
            continue
        gear, _clamped = clamp_smart_gear(int(item.gear))
        basis = (item.basis or "").strip()
        assignments[nid] = (gear, basis)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="alloc_word_length",
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        industry_profile=rendered.industry_profile_version,
    )
    merge_job_snapshot(
        db,
        job,
        claim,
        stream="alloc_word_length",
        batch=bi + 1,
        total_batches=total_batches,
        assigned=len(assignments),
    )
    db.commit()


def assign_gears_via_llm(
    db: Session,
    job: Job,
    *,
    claim: ExecutionClaim,
    project_id: str,
    user_id: str,
    leaves: list[OutlineNode],
    score_points: dict[str, float],
    load_refs: Callable[[str | None], list[str] | None],
) -> dict[str, tuple[int, str]]:
    """分批调用 LLM；返回 node_id → (gear, basis)。失败批跳过由调用方降级。"""
    if not leaves:
        return {}

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = None
    if defaults:
        default_ref = defaults.write_model_ref or defaults.plan_model_ref
    resolved = resolve_llm_for_user(db, user_id, model_ref=None, default_ref=default_ref)

    by_id = {n.id: n for n in leaves}
    all_by_id = {n.id: n for n in OutlineRepository(db).list_flat(project_id)}
    scores = _score_catalog(db, project_id)
    score_name = {s["id"]: s["name"] for s in scores}
    score_index = format_score_short_index(
        [{"id": s["id"], "name": s["name"], "points": s["points"]} for s in scores],
        limit=500,
    )
    biz = load_project_biz(db, project_id)
    actor = db.get(User, user_id)

    assignments: dict[str, tuple[int, str]] = {}
    total_batches = max(1, (len(leaves) + _BATCH_SIZE - 1) // _BATCH_SIZE)

    # 主线程装配全部 batch prompt
    prepared: list[tuple[int, RenderedPrompt]] = []
    for bi, start in enumerate(range(0, len(leaves), _BATCH_SIZE)):
        chunk = leaves[start : start + _BATCH_SIZE]
        payload_leaves = []
        for n in chunk:
            refs = load_refs(n.score_refs_json) or []
            ref_desc = [
                {"id": rid, "name": score_name.get(rid, ""), "points": score_points.get(rid, 0)}
                for rid in refs
            ]
            payload_leaves.append(
                {
                    "node_id": n.id,
                    "path": _leaf_path(n, all_by_id),
                    "title": n.title,
                    "score_refs": ref_desc,
                }
            )
        rendered = render_outline_word_length(
            allowed_gears=_GEARS_CSV,
            score_catalog=score_index,
            leaf_payload=json.dumps({"leaves": payload_leaves}, ensure_ascii=False),
            biz_type=biz.biz_type,
        )
        prepared.append((bi, rendered))

    parallelism = _llm_job_parallelism()
    use_parallel = parallelism > 1 and len(prepared) > 1

    if use_parallel:
        logger.info(
            "word_length parallel batches=%s workers=%s project=%s",
            len(prepared),
            parallelism,
            project_id,
        )
        pool = ThreadPoolExecutor(max_workers=parallelism)
        try:
            futures = {
                pool.submit(
                    _invoke_word_length_llm,
                    rendered=rendered,
                    resolved=resolved,
                ): (bi, rendered)
                for bi, rendered in prepared
            }
            for fut in as_completed(futures):
                bi, rendered = futures[fut]
                try:
                    llm_out = fut.result()
                    _apply_word_length_batch(
                        db,
                        job,
                        claim=claim,
                        user_id=user_id,
                        project_id=project_id,
                        actor=actor,
                        resolved=resolved,
                        by_id=by_id,
                        bi=bi,
                        total_batches=total_batches,
                        rendered=rendered,
                        llm_out=llm_out,
                        assignments=assignments,
                    )
                except (LlmError, Exception) as exc:  # noqa: BLE001
                    logger.warning(
                        "alloc_word_length batch failed project=%s batch=%s: %s",
                        project_id,
                        bi,
                        exc,
                    )
                    merge_job_snapshot(
                        db,
                        job,
                        claim,
                        stream="alloc_word_length",
                        batch=bi + 1,
                        total_batches=total_batches,
                        error=str(exc)[:200],
                    )
                    continue
        finally:
            # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
            pool.shutdown(wait=True, cancel_futures=True)
        return assignments

    for bi, rendered in prepared:
        try:
            llm_out = _invoke_word_length_llm(rendered=rendered, resolved=resolved)
            _apply_word_length_batch(
                db,
                job,
                claim=claim,
                user_id=user_id,
                project_id=project_id,
                actor=actor,
                resolved=resolved,
                by_id=by_id,
                bi=bi,
                total_batches=total_batches,
                rendered=rendered,
                llm_out=llm_out,
                assignments=assignments,
            )
        except (LlmError, Exception) as exc:  # noqa: BLE001
            logger.warning(
                "alloc_word_length batch failed project=%s batch=%s: %s",
                project_id,
                bi,
                exc,
            )
            merge_job_snapshot(
                db,
                job,
                claim,
                stream="alloc_word_length",
                batch=bi + 1,
                total_batches=total_batches,
                error=str(exc)[:200],
            )
            continue

    return assignments
