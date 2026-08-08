"""目录 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.jobs.fencing import LeaseLostError, assert_can_publish
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context import (
    build_parse_context,
    chapter_preview_system_prompt,
    chapter_preview_user_prompt,
    direction_one_system_prompt,
    direction_one_user_prompt,
    directions_system_prompt,
    directions_user_prompt,
    format_directions_block,
    load_catalog_basis,
    outline_user_prompt,
)
from app.domains.plan.models import WritingPlan
from app.domains.outline.direction_structure import (
    STRUCTURE_RETRY_HINT,
    direction_content_is_structured,
)
from app.domains.outline.errors import OutlineGenerateError, OutlineNotFoundError
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.service import OutlineService
from app.domains.outline.stream_peek import (
    finalize_direction_content,
    peek_direction_content,
    peek_preview_items,
)
from app.domains.outline.tree import nodes_from_llm_items, nodes_from_llm_text
from app.domains.jobs.progress import publish_job_progress
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import extract_json_array
from app.integrations.llm.prompts.outline import render_outline_generate
from app.integrations.llm.prompts import RenderedPrompt

logger = logging.getLogger(__name__)

# 弹窗流式：阈值低于写章，优先首字可见
_DIR_STREAM_MIN_CHARS = 48
_DIR_STREAM_MIN_SEC = 0.25
_PREVIEW_STREAM_MIN_SEC = 0.35


class OutlineJobError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _outline_messages(
    *,
    plan_text: str,
    parse_ctx: str,
    basis_mode: str,
    catalog: list[str],
    catalog_style: str | None = None,
    catalog_level: int | None = None,
    chapter_depths: dict[str, int] | None = None,
    catalog_chapters: list[str] | None = None,
    directions_block: str | None = None,
) -> RenderedPrompt:
    """按目录依据模式装配 RenderedPrompt：score 走评分骨架，其余走目录列表骨架。"""
    # 非 score 但依据列表为空时回退评分骨架，避免空壳提示
    effective = basis_mode if (basis_mode == "score" or catalog) else "score"
    max_level = catalog_level if catalog_level is not None else 4
    return render_outline_generate(
        user_content=outline_user_prompt(
            plan_text=plan_text,
            parse_ctx=parse_ctx,
            basis_mode=effective,
            catalog_style=catalog_style,
            catalog_level=catalog_level,
            chapter_depths=chapter_depths,
            catalog_chapters=catalog_chapters,
            directions_block=directions_block,
        ),
        basis_mode=effective,
        max_level=max_level,
    )


def _unmapped_score_ids(
    db: Session,
    project_id: str,
    nodes: list[OutlineNode],
    load_refs,
) -> list[str]:
    """解析结果中有 id 但目录节点未引用的评分项（软提示，不阻断 Job）。"""
    row = db.get(ParseResult, project_id)
    if row is None:
        return []
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        return []
    all_ids = {str(x["id"]) for x in normalize_score_items(raw_scores)}
    used: set[str] = set()
    for node in nodes:
        refs = load_refs(node.score_refs_json)
        if refs:
            used.update(str(r) for r in refs)
    return sorted(all_ids - used)


def _apply_directions_llm(
    directions: list[OutlineDirection],
    raw_items: list[dict],
) -> int:
    """优先按 title 匹配写入 content_md，避免批量 LLM 乱序错配；无标题命中再回退索引。"""
    by_title = {
        str(x.get("title") or "").strip(): str(x.get("content") or x.get("content_md") or "").strip()
        for x in raw_items
        if str(x.get("title") or "").strip()
    }
    updated = 0
    for idx, row in enumerate(directions):
        content = by_title.get(row.title.strip(), "")
        if not content and idx < len(raw_items):
            item = raw_items[idx]
            content = str(item.get("content") or item.get("content_md") or "").strip()
        if content:
            row.content_md = content
            updated += 1
    return updated


def _resolve_llm(db: Session, user_id: str, job: Job, payload: dict) -> tuple:
    model_ref_override = payload.get("model_ref")
    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.write_model_ref if defaults else None
    if not default_ref and defaults:
        default_ref = defaults.plan_model_ref
    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc
    return resolved


def _llm_direction_content(
    *,
    db: Session,
    job: Job,
    user_id: str,
    project_id: str,
    resolved,
    chapter_title: str,
    plan_text: str,
    parse_ctx: str,
    current_content: str | None,
    extra_require: str | None,
    operation: str,
    direction_id: str | None = None,
    stream_commit: bool = False,
) -> str:
    """单章编写方向一次 LLM 调用；可选流式增量写入 content_md。"""
    messages = [
        ChatMessage(role="system", content=direction_one_system_prompt()),
        ChatMessage(
            role="user",
            content=direction_one_user_prompt(
                chapter_title,
                plan_text,
                parse_ctx,
                current_content=current_content,
                extra_require=extra_require,
            ),
        ),
    ]

    last_commit_len = 0
    last_commit_at = 0.0

    def _on_delta(accumulated: str) -> None:
        """流式只推 SSE；正式 content_md 由调用方在成功后写入。"""
        nonlocal last_commit_len, last_commit_at
        if not stream_commit or not direction_id:
            return
        body = peek_direction_content(accumulated)
        if not body:
            return
        now = time.monotonic()
        grew = len(body) - last_commit_len
        first = last_commit_len == 0
        if (
            not first
            and grew < _DIR_STREAM_MIN_CHARS
            and (now - last_commit_at) < _DIR_STREAM_MIN_SEC
        ):
            return
        last_commit_len = len(body)
        last_commit_at = now
        publish_job_progress(
            db,
            job,
            {
                "stream": operation,
                "direction_id": direction_id,
                "chars": len(body),
                "stream_text": body[-800:] if len(body) > 800 else body,
            },
        )

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            max_tokens=1800,
            on_delta=_on_delta,
        )
        raw = llm_out.content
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
            operation=operation,
            status="failed",
            error_code="llm_error",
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
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
    )

    content = finalize_direction_content(raw)
    if not content:
        raise OutlineJobError("模型未返回编写方向正文")
    return content


def _generate_direction_content_with_retry(
    *,
    db: Session,
    job: Job,
    user_id: str,
    project_id: str,
    resolved,
    chapter_title: str,
    plan_text: str,
    parse_ctx: str,
    current_content: str | None,
    extra_require: str | None,
    operation: str,
    direction_id: str | None = None,
    stream_commit: bool = False,
) -> str:
    """生成单章方向；结构不合格时带 STRUCTURE_RETRY_HINT 再试一次。"""
    content = _llm_direction_content(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        chapter_title=chapter_title,
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        current_content=current_content,
        extra_require=extra_require,
        operation=operation,
        direction_id=direction_id,
        stream_commit=stream_commit,
    )
    if direction_content_is_structured(content):
        return content

    retry_extra = STRUCTURE_RETRY_HINT
    if extra_require and extra_require.strip():
        retry_extra = f"{extra_require.strip()}\n{STRUCTURE_RETRY_HINT}"
    logger.info(
        "direction structure weak, retry once project=%s title=%s",
        project_id,
        chapter_title[:40],
    )
    try:
        return _llm_direction_content(
            db=db,
            job=job,
            user_id=user_id,
            project_id=project_id,
            resolved=resolved,
            chapter_title=chapter_title,
            plan_text=plan_text,
            parse_ctx=parse_ctx,
            current_content=content,
            extra_require=retry_extra,
            operation=f"{operation}_retry",
            direction_id=direction_id,
            stream_commit=stream_commit,
        )
    except OutlineJobError:
        # 重试失败仍保留首轮结果，避免整批 Job 失败
        return content


def handle_gen_outline_direction_one(db: Session, job: Job) -> dict:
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

    resolved = _resolve_llm(db, user_id, job, payload)

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划。）"
    parse_ctx = build_parse_context(db, project_id, md_limit=2800, purpose="directions")
    # 清空旧文，流式增量写入时前端可直接轮询 content_md
    prior = direction.content_md
    direction.content_md = ""
    db.commit()
    content = _generate_direction_content_with_retry(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        chapter_title=direction.title,
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        current_content=prior,
        extra_require=direction.extra_require,
        operation="gen_outline_direction_one",
        direction_id=direction.id,
        stream_commit=True,
    )

    direction.content_md = content
    db.commit()
    return {
        "project_id": project_id,
        "direction_id": direction_id,
        "model_ref": resolved.model_ref,
        "structured": direction_content_is_structured(content),
    }


def handle_gen_outline_chapter_preview(db: Session, job: Job) -> dict:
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
    parse_ctx = build_parse_context(db, project_id, md_limit=2400, purpose="outline")
    messages = [
        ChatMessage(role="system", content=chapter_preview_system_prompt(level)),
        ChatMessage(
            role="user",
            content=chapter_preview_user_prompt(
                direction.title,
                direction.content_md,
                plan_text,
                parse_ctx,
                catalog_style=catalog_style,
                catalog_level=level,
                extra_require=extra_require,
            ),
        ),
    ]

    direction_row_id = direction.id
    direction.preview_json = "[]"
    db.commit()

    last_item_n = 0
    last_commit_at = 0.0

    def _on_preview_delta(accumulated: str) -> None:
        nonlocal last_item_n, last_commit_at
        items = peek_preview_items(accumulated)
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
        publish_job_progress(
            db,
            job,
            {
                "stream": "gen_outline_chapter_preview",
                "direction_id": direction_row_id,
                "item_count": last_item_n,
                "nodes": items,
            },
        )

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            max_tokens=min(3200, 700 + level * 450),
            on_delta=_on_preview_delta,
        )
        raw = llm_out.content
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
        status="succeeded",
    )

    try:
        raw_items = extract_json_array(raw, kind="目录")
    except LlmError:
        raw_items = peek_preview_items(raw)
        if not raw_items:
            raise OutlineJobError("模型未返回可解析的章目录预览") from None

    direction.preview_json = json.dumps(raw_items, ensure_ascii=False)
    db.commit()
    return {
        "project_id": project_id,
        "direction_id": direction_id,
        "preview_count": len(raw_items),
        "model_ref": resolved.model_ref,
    }


def _llm_directions_batch(
    *,
    db: Session,
    job: Job,
    user_id: str,
    project_id: str,
    resolved,
    chapters: list[str],
    plan_text: str,
    parse_ctx: str,
    operation: str,
    direction_rows: list[OutlineDirection] | None = None,
) -> list[dict]:
    """一次生成多章编写方向（小批量）；流式时按完整对象增量落库。"""
    messages = [
        ChatMessage(role="system", content=directions_system_prompt()),
        ChatMessage(
            role="user",
            content=directions_user_prompt(chapters, plan_text, parse_ctx),
        ),
    ]
    last_item_n = 0
    last_commit_at = 0.0
    rows = direction_rows or []

    def _on_batch_delta(accumulated: str) -> None:
        nonlocal last_item_n, last_commit_at
        if not rows:
            return
        items = peek_preview_items(accumulated)
        if not items:
            return
        now = time.monotonic()
        if len(items) <= last_item_n and (now - last_commit_at) < 0.35:
            return
        _apply_directions_llm(rows, items)
        db.commit()
        last_item_n = len(items)
        last_commit_at = now
        publish_job_progress(
            db,
            job,
            {
                "stream": "directions_batch",
                "item_count": last_item_n,
                "chapter_titles": [d.title for d in rows[: last_item_n]],
            },
        )

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            max_tokens=min(4800, 1400 * max(1, len(chapters))),
            on_delta=_on_batch_delta if rows else None,
        )
        raw = llm_out.content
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
            operation=operation,
            status="failed",
            error_code="llm_error",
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
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
    )
    try:
        return extract_json_array(raw, kind="目录")
    except LlmError as exc:
        peeked = peek_preview_items(raw)
        if peeked:
            return peeked
        raise OutlineJobError(exc.message) from exc


def handle_gen_outline_directions(db: Session, job: Job) -> dict:
    """批量编写方向：每批最多 3 章一次生成，结构弱的再单章补强。"""
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if not user_id:
        raise OutlineJobError("Job 缺少 user_id")

    repo = OutlineRepository(db)
    directions = repo.list_directions(project_id)
    if not directions:
        raise OutlineJobError("编写方向未初始化，请先触发生成")

    payload = json.loads(job.payload_json or "{}")
    resolved = _resolve_llm(db, user_id, job, payload)

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划。）"
    parse_ctx = build_parse_context(db, project_id, md_limit=1800, purpose="directions")

    batch_size = 3
    count = 0
    structured_n = 0
    for start in range(0, len(directions), batch_size):
        raw_chunk = directions[start : start + batch_size]
        # Job 重试时跳过已有结构化内容的章，避免从头重生成
        chunk = [
            d
            for d in raw_chunk
            if not (
                (d.content_md or "").strip()
                and direction_content_is_structured(d.content_md or "")
            )
        ]
        for d in raw_chunk:
            if d not in chunk and direction_content_is_structured(d.content_md or ""):
                count += 1
                structured_n += 1
        if not chunk:
            continue
        titles = [d.title for d in chunk]
        try:
            raw_items = _llm_directions_batch(
                db=db,
                job=job,
                user_id=user_id,
                project_id=project_id,
                resolved=resolved,
                chapters=titles,
                plan_text=plan_text,
                parse_ctx=parse_ctx,
                operation="gen_outline_directions_batch",
                direction_rows=chunk,
            )
            _apply_directions_llm(chunk, raw_items)
        except OutlineJobError:
            # 整批失败则退回逐章，保证可完成
            logger.warning(
                "directions batch failed, fallback serial project=%s start=%s",
                project_id,
                start,
            )
            for direction in chunk:
                direction.content_md = _generate_direction_content_with_retry(
                    db=db,
                    job=job,
                    user_id=user_id,
                    project_id=project_id,
                    resolved=resolved,
                    chapter_title=direction.title,
                    plan_text=plan_text,
                    parse_ctx=parse_ctx,
                    current_content=None,
                    extra_require=direction.extra_require,
                    operation="gen_outline_directions",
                    direction_id=direction.id,
                    stream_commit=True,
                )

        for direction in chunk:
            content = (direction.content_md or "").strip()
            if not content or not direction_content_is_structured(content):
                direction.content_md = _generate_direction_content_with_retry(
                    db=db,
                    job=job,
                    user_id=user_id,
                    project_id=project_id,
                    resolved=resolved,
                    chapter_title=direction.title,
                    plan_text=plan_text,
                    parse_ctx=parse_ctx,
                    current_content=content or None,
                    extra_require=direction.extra_require,
                    operation="gen_outline_directions",
                    direction_id=direction.id,
                    stream_commit=True,
                )
            count += 1
            if direction_content_is_structured(direction.content_md or ""):
                structured_n += 1
        # 逐批落盘，长任务中断时可保留已完成章
        db.commit()

    return {
        "project_id": project_id,
        "count": count,
        "structured_count": structured_n,
        "model_ref": resolved.model_ref,
    }


def handle_gen_outline(db: Session, job: Job) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if not user_id:
        raise OutlineJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    model_ref_override = payload.get("model_ref")

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.write_model_ref if defaults else None
    if not default_ref and defaults:
        default_ref = defaults.plan_model_ref

    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划，请结合招文自拟目录。）"
    catalog_style: str | None = None
    catalog_level: int | None = None
    chapter_depths: dict[str, int] | None = None
    catalog_chapters: list[str] | None = None
    if plan and plan.meta_json:
        try:
            meta = json.loads(plan.meta_json)
            if isinstance(meta, dict):
                if isinstance(meta.get("catalog_style"), str):
                    catalog_style = meta["catalog_style"]
                if isinstance(meta.get("catalog_level"), int):
                    catalog_level = meta["catalog_level"]
                raw_depths = meta.get("chapter_depths")
                if isinstance(raw_depths, dict):
                    cleaned: dict[str, int] = {}
                    for key, val in raw_depths.items():
                        if not isinstance(key, str):
                            continue
                        try:
                            n = int(val)
                        except (TypeError, ValueError):
                            continue
                        if 3 <= n <= 7:
                            cleaned[key] = n
                    chapter_depths = cleaned or None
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
    basis_mode, catalog = load_catalog_basis(db, project_id)
    parse_ctx = build_parse_context(db, project_id, md_limit=1800, purpose="outline")
    repo = OutlineRepository(db)
    dir_rows = repo.list_directions(project_id)
    directions_block: str | None = None
    if dir_rows:
        directions_block = format_directions_block([(d.title, d.content_md) for d in dir_rows])
    messages = _outline_messages(
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        basis_mode=basis_mode,
        catalog=catalog,
        catalog_style=catalog_style,
        catalog_level=catalog_level,
        chapter_depths=chapter_depths,
        catalog_chapters=catalog_chapters,
        directions_block=directions_block,
    )
    rendered = messages
    chat_messages = list(rendered.messages)

    last_node_n = 0
    last_commit_at = 0.0

    def _on_outline_delta(accumulated: str) -> None:
        """流式只推进度；正式目录仅在成功 + fencing 后一次性 replace_all。"""
        nonlocal last_node_n, last_commit_at
        items = peek_preview_items(accumulated)
        if not items:
            return
        now = time.monotonic()
        try:
            nodes = nodes_from_llm_items(project_id, items, repo.dumps_score_refs)
        except LlmError:
            return
        if len(nodes) <= last_node_n and (now - last_commit_at) < 0.4:
            return
        last_node_n = len(nodes)
        last_commit_at = now
        titles = [n.title for n in nodes[:12]]
        publish_job_progress(
            db,
            job,
            {
                "stream": "outline_tree",
                "node_count": last_node_n,
                "partial": True,
                "preview_titles": titles,
            },
        )

    try:
        llm_out = openai_compat.chat_stream(
            messages=chat_messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_on_outline_delta,
        )
        raw = llm_out.content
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
            operation="gen_outline",
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
            context_truncated=rendered.context_truncated,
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
        operation="gen_outline",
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
        output_chars=len(raw or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        retries=llm_out.retries,
    )

    try:
        nodes = nodes_from_llm_text(
            project_id,
            raw,
            repo.dumps_score_refs,
        )
    except LlmError as exc:
        peeked = peek_preview_items(raw)
        if not peeked:
            raise OutlineJobError(exc.message) from exc
        try:
            nodes = nodes_from_llm_items(project_id, peeked, repo.dumps_score_refs)
        except LlmError as exc2:
            raise OutlineJobError(exc2.message) from exc2

    # 正式发布前：取消与租约 fencing
    db.refresh(job)
    if job.cancel_requested:
        raise OutlineJobError("用户取消")
    try:
        assert_can_publish(db, job, claim_generation=int(job.claim_generation or 0))
    except LeaseLostError as exc:
        raise OutlineJobError(exc.message) from exc

    repo.replace_all(project_id, nodes)
    db.commit()

    from app.domains.outline.score_coverage import compute_score_coverage

    coverage = compute_score_coverage(db, project_id)
    result: dict = {
        "project_id": project_id,
        "node_count": len(nodes),
        "model_ref": resolved.model_ref,
        "basis_mode": basis_mode,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        **coverage.to_dict(),
    }
    return result


def handle_alloc_word_length(db: Session, job: Job) -> dict:
    """智能篇幅：LLM 批量选离散档 + basis，失败批权重降级；再推进 WRITE。"""
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    try:
        return OutlineService(db).apply_smart_word_length_and_advance(
            project_id,
            user_id=user_id,
            job_id=job.id,
        )
    except OutlineNotFoundError as exc:
        raise OutlineJobError(exc.message) from exc
    except OutlineGenerateError as exc:
        raise OutlineJobError(exc.message) from exc
