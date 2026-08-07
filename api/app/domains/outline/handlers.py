"""目录 Job 处理器。"""

from __future__ import annotations

import json
import logging
import re

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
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
    outline_system_prompt,
    outline_user_prompt,
)
from app.domains.plan.models import WritingPlan
from app.domains.outline.direction_structure import (
    STRUCTURE_RETRY_HINT,
    direction_content_is_structured,
)
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.tree import _extract_json_array, nodes_from_llm_text
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm import openai_compat

logger = logging.getLogger(__name__)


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
) -> list[ChatMessage]:
    """按目录依据模式组装 prompt：score 走评分骨架，其余走目录列表骨架。"""
    # 非 score 但依据列表为空时回退评分骨架，避免空壳提示
    effective = basis_mode if (basis_mode == "score" or catalog) else "score"
    max_level = catalog_level if catalog_level is not None else 4
    return [
        ChatMessage(role="system", content=outline_system_prompt(effective, max_level=max_level)),
        ChatMessage(
            role="user",
            content=outline_user_prompt(
                plan_text=plan_text,
                parse_ctx=parse_ctx,
                basis_mode=effective,
                catalog_style=catalog_style,
                catalog_level=catalog_level,
                chapter_depths=chapter_depths,
                catalog_chapters=catalog_chapters,
                directions_block=directions_block,
            ),
        ),
    ]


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


def _extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LlmError("模型未返回可解析的 JSON 对象")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LlmError("编写方向 JSON 解析失败") from exc
    if not isinstance(data, dict):
        raise LlmError("编写方向 JSON 应为对象")
    return data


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
) -> str:
    """单章编写方向一次 LLM 调用，返回 content 正文。"""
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
    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            # 280-650 字 + JSON/换行转义；留余量避免截断导致解析失败
            max_tokens=1800,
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
        obj = _extract_json_object(raw)
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc

    content = str(obj.get("content") or obj.get("content_md") or "").strip()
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
    content = _generate_direction_content_with_retry(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        chapter_title=direction.title,
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        current_content=direction.content_md,
        extra_require=direction.extra_require,
        operation="gen_outline_direction_one",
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

    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            # 章内预览：按层级给额度，避免无限拉长
            max_tokens=min(3200, 700 + level * 450),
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
        raw_items = _extract_json_array(raw)
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc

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
) -> list[dict]:
    """一次生成多章编写方向（小批量），返回原始 JSON 对象列表。"""
    messages = [
        ChatMessage(role="system", content=directions_system_prompt()),
        ChatMessage(
            role="user",
            content=directions_user_prompt(chapters, plan_text, parse_ctx),
        ),
    ]
    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            max_tokens=min(4800, 1400 * max(1, len(chapters))),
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
        return _extract_json_array(raw)
    except LlmError as exc:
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
    parse_ctx = build_parse_context(db, project_id, md_limit=2800, purpose="directions")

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
    parse_ctx = build_parse_context(db, project_id, md_limit=2800, purpose="outline")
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

    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            # 全书目录较大，仍封顶避免失控长输出
            max_tokens=8000,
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
    )

    try:
        nodes = nodes_from_llm_text(
            project_id,
            raw,
            repo.dumps_score_refs,
        )
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc

    repo.replace_all(project_id, nodes)
    db.commit()

    result: dict = {
        "project_id": project_id,
        "node_count": len(nodes),
        "model_ref": resolved.model_ref,
        "basis_mode": basis_mode,
    }
    unmapped = _unmapped_score_ids(db, project_id, nodes, repo.loads_score_refs)
    if unmapped:
        result["unmapped_score_ids"] = unmapped
    return result
