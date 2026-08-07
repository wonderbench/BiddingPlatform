"""目录 Job 处理器。"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context import (
    build_parse_context,
    load_catalog_basis,
    outline_system_prompt,
    outline_user_prompt,
)
from app.domains.plan.models import WritingPlan
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.tree import nodes_from_llm_text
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
) -> list[ChatMessage]:
    """按目录依据模式组装 prompt：score 走评分骨架，其余走目录列表骨架。"""
    # 非 score 但依据列表为空时回退评分骨架，避免空壳提示
    effective = basis_mode if (basis_mode == "score" or catalog) else "score"
    return [
        ChatMessage(role="system", content=outline_system_prompt(effective)),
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
    parse_ctx = build_parse_context(db, project_id, md_limit=4000)
    messages = _outline_messages(
        plan_text=plan_text,
        parse_ctx=parse_ctx,
        basis_mode=basis_mode,
        catalog=catalog,
        catalog_style=catalog_style,
        catalog_level=catalog_level,
        chapter_depths=chapter_depths,
        catalog_chapters=catalog_chapters,
    )

    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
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

    repo = OutlineRepository(db)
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
