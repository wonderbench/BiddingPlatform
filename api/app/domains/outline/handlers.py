"""目录 Job 处理器。"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.domains.jobs.models import Job
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context import build_parse_context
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
    parse_ctx = build_parse_context(db, project_id, md_limit=4000)

    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标技术标目录专家。仅输出 JSON 数组，不要 Markdown 说明。"
                "每项字段：title（字符串）、level（1-3 整数）、target_words（整数，可选）、"
                "score_refs（字符串数组，元素为招文「评分要点」列表中的 [id]）。"
                "以评分项为骨架逐项响应；每个叶子或相关节点应引用对应 score id；"
                "无法映射时可置 score_refs 为空数组。"
                "层级用 level 表示，数组顺序即文档顺序。"
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"写作规划：\n{plan_text[:4000]}\n\n招文信息：\n{parse_ctx}\n\n"
                "请生成 8-25 个节点的技术标目录 JSON 数组；"
                "招文中的评分要点已带 [id]，请在 score_refs 中引用。"
            ),
        ),
    ]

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
    }
    unmapped = _unmapped_score_ids(db, project_id, nodes, repo.loads_score_refs)
    if unmapped:
        result["unmapped_score_ids"] = unmapped
    return result
