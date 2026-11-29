"""编写方向单章目录预览 Job 处理器。"""

from __future__ import annotations

import json
import time

from sqlalchemy.orm import Session
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.plan.prompt_inputs import load_project_biz
from app.domains.outline.llm_schemas import OutlineLlmOutput
from app.domains.outline.models import OutlineDirection
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.stream_peek import peek_preview_items
from app.domains.jobs.progress import merge_job_snapshot
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import LlmCancelled, LlmError
from app.integrations.llm.json_util import (
    extract_and_validate_object,
    extract_json_array,
    reject_if_finish_length,
)
from app.integrations.llm.prompts.outline import render_outline_preview
from app.integrations.llm.structured_chat import chat_structured_stream

from app.domains.outline.handlers.common import (
    _make_stream_abort,
    _PREVIEW_STREAM_MIN_SEC,
    _raise_if_cancelled,
    _resolve_llm,
    OutlineJobError,
)


def handle_gen_outline_chapter_preview(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id or not user_id:
        raise OutlineJobError("Job 缺少 project_id 或 user_id")

    payload = json.loads(job.payload_json or "{}")
    direction_id = str(payload.get("direction_id") or "")
    if not direction_id:
        raise OutlineJobError("Job 缺少 direction_id")

    repo = OutlineRepository(db)
    direction = repo.get_direction(project_id, direction_id)
    if direction is None:
        raise OutlineJobError("编写方向不存在")

    catalog_style = payload.get("catalog_style") if payload.get("catalog_style") is not None else direction.catalog_style
    catalog_level = payload.get("catalog_level") if payload.get("catalog_level") is not None else direction.catalog_level
    extra_require = payload.get("extra_require") if payload.get("extra_require") is not None else direction.extra_require

    if payload.get("catalog_style") is not None:
        direction.catalog_style = str(payload["catalog_style"]).strip() or None
    if payload.get("catalog_level") is not None:
        direction.catalog_level = int(payload["catalog_level"])
    if payload.get("extra_require") is not None:
        direction.extra_require = str(payload["extra_require"]).strip() or None

    level = catalog_level if catalog_level is not None else 4
    level = max(3, min(7, int(level)))

    resolved = _resolve_llm(db, user_id, job, payload)

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划。）"
    biz = load_project_biz(db, project_id)
    dir_key = (getattr(direction, "chapter_key", None) or "").strip()
    dir_block = (
        f"chapter_key={dir_key}｜{direction.title}\n{(direction.content_md or '（待补充）')[:2200]}"
        if dir_key
        else (direction.content_md or "（待补充）")[:2200]
    )
    # 单章预览经 ChapterQuery 装配章级上下文（禁止仅全局文首）
    from app.domains.plan.chapter_context import (
        ChapterQuery,
        assemble_chapter_context,
        format_chapter_context_compact,
    )

    preview_pack = assemble_chapter_context(
        db,
        ChapterQuery(
            project_id=project_id,
            chapter_key=dir_key or None,
            title=direction.title or "",
            l1_direction_md=direction.content_md or "",
            biz_type=biz.biz_type,
            biz_subtype=biz.biz_subtype,
            biz_detail=biz.biz_detail,
        ),
        plan_text=plan_text,
    )
    compact = format_chapter_context_compact(preview_pack)
    # 分母与分批树同源：有正式方向用方向数，否则至少 1
    n_chapters = max(1, len(repo.list_directions(project_id)))
    rendered = render_outline_preview(
        catalog_basis=f"本章：{direction.title}" + (f"（chapter_key={dir_key}）" if dir_key else ""),
        directions=dir_block,
        plan_excerpt=(compact or plan_text or "")[:1800],
        score_catalog=str(preview_pack.get("score_details") or "")[:1200]
        or build_parse_context(db, project_id, md_limit=1200, purpose="outline"),
        hard_facts=str(preview_pack.get("hard_facts") or "（见评分与招文）")[:800],
        user_requirements=str(extra_require or ""),
        catalog_style=str(catalog_style or "通用"),
        target_depth=level,
        chapter_title=direction.title or "",
        total_chapters=n_chapters,
        biz_type=biz.biz_type,
        biz_subtype=biz.biz_subtype,
        biz_detail=biz.biz_detail,
    )
    messages = list(rendered.messages)

    direction_row_id = direction.id
    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        raise OutlineJobError(exc.message) from exc
    direction.preview_json = "[]"
    db.commit()

    last_item_n = 0
    last_commit_at = 0.0

    def _on_preview_delta(accumulated: str) -> None:
        nonlocal last_item_n, last_commit_at
        items = peek_preview_items(accumulated)
        if not items:
            # 尝试对象 nodes
            try:
                from app.integrations.llm.json_util import extract_json_object

                obj = extract_json_object(accumulated, kind="目录预览")
                if isinstance(obj, dict) and isinstance(obj.get("nodes"), list):
                    items = obj["nodes"]
            except Exception:
                return
        if not items:
            return
        now = time.monotonic()
        if len(items) <= last_item_n and (now - last_commit_at) < _PREVIEW_STREAM_MIN_SEC:
            return
        row = db.get(OutlineDirection, direction_row_id)
        if row is None or row.project_id != project_id:
            return
        row.preview_json = json.dumps(items, ensure_ascii=False)
        db.commit()
        last_item_n = len(items)
        last_commit_at = now
        merge_job_snapshot(
            db,
            job,
            claim,
            stream="gen_outline_chapter_preview",
            direction_id=direction_row_id,
            item_count=last_item_n,
            nodes=items,
        )

    try:
        llm_out = chat_structured_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            protocol=resolved.protocol,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_on_preview_delta,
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
            operation="gen_outline_chapter_preview",
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
        )
        raise OutlineJobError(exc.message) from exc

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="gen_outline_chapter_preview",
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

    try:
        reject_if_finish_length(llm_out, kind="目录预览")
        dto = extract_and_validate_object(raw or "", model=OutlineLlmOutput, kind="目录预览")
        if dir_key:
            expected_one = [(dir_key, direction.title or "")]
            dto = dto.keep_expected_l1_subtrees(expected_one)
            dto.assert_l1_chapter_keys(expected_one)
        raw_items = [
            {
                "title": n.title,
                "level": n.level,
                "score_refs": list(n.score_refs),
                "node_key": n.node_key,
                "parent_key": n.parent_key,
                "chapter_key": n.chapter_key,
            }
            for n in dto.nodes
        ]
    except (LlmError, ValueError) as exc:
        if dir_key:
            raise OutlineJobError(str(exc) if not isinstance(exc, LlmError) else exc.message) from exc
        try:
            raw_items = extract_json_array(raw or "", kind="目录")
        except LlmError:
            raw_items = peek_preview_items(raw or "")
            if not raw_items:
                raise OutlineJobError("模型未返回可解析的章目录预览") from None

    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        raise OutlineJobError(exc.message) from exc
    direction.preview_json = json.dumps(raw_items, ensure_ascii=False)
    db.commit()
    return {
        "project_id": project_id,
        "direction_id": direction_id,
        "preview_count": len(raw_items),
        "model_ref": resolved.model_ref,
        "formal_published": True,
    }
