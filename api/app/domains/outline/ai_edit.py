"""目录 AI 扩展 / 优化 / 差异化 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.jobs.models import Job
from app.domains.jobs.progress import publish_job_progress
from app.domains.outline.ai_edit_prompts import (
    diff_system_prompt,
    diff_user_prompt,
    expand_system_prompt,
    expand_user_prompt,
    optimize_system_prompt,
    optimize_user_prompt,
    serialize_subtree_text,
)
from app.domains.outline.handlers import OutlineJobError, _resolve_llm
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.stream_peek import peek_preview_items
from app.domains.plan.context import build_parse_context
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.json_util import extract_json_array

logger = logging.getLogger(__name__)

_AI_STREAM_MIN_SEC = 0.35


def _raw_children(item: dict) -> list:
    kids = item.get("children")
    return kids if isinstance(kids, list) else []


def _nested_to_public_dicts(items: list, base_level: int) -> list[dict]:
    """将 LLM 嵌套 title/children 转为带 level 的预览树（无 id，前端分配）。"""
    level = max(1, min(6, base_level))
    out: list[dict] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        child_level = min(6, level + 1)
        children = _nested_to_public_dicts(_raw_children(item), child_level)
        out.append(
            {
                "title": title[:512],
                "level": level,
                "children": children,
                "sort": idx,
            }
        )
    return out


def _chat_json_array(
    *,
    db: Session,
    job: Job,
    user_id: str,
    project_id: str,
    resolved,
    messages: list[ChatMessage],
    operation: str,
    max_tokens: int | None = None,
    base_level: int = 1,
    result_meta: dict | None = None,
) -> list[dict]:
    last_item_n = 0
    last_commit_at = 0.0
    meta = result_meta or {}

    def _on_delta(accumulated: str) -> None:
        nonlocal last_item_n, last_commit_at
        items = peek_preview_items(accumulated)
        if not items:
            return
        now = time.monotonic()
        if len(items) <= last_item_n and (now - last_commit_at) < _AI_STREAM_MIN_SEC:
            return
        nodes = _nested_to_public_dicts(items, base_level)
        if not nodes:
            return
        last_item_n = len(items)
        last_commit_at = now
        payload = {
            **meta,
            "partial": True,
            "stream": operation,
            "nodes": nodes,
            "item_count": last_item_n,
        }
        publish_job_progress(db, job, payload)

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            max_tokens=max_tokens,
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

    try:
        raw_items = extract_json_array(raw, kind="目录")
    except LlmError as exc:
        raw_items = peek_preview_items(raw)
        if not raw_items:
            raise OutlineJobError(exc.message) from exc
    if not raw_items:
        raise OutlineJobError("模型返回的目录为空")
    return raw_items


def _require_job_ids(job: Job) -> tuple[str, str]:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id or not user_id:
        raise OutlineJobError("Job 缺少 project_id 或 user_id")
    return project_id, user_id


def handle_outline_ai_expand(db: Session, job: Job) -> dict:
    project_id, user_id = _require_job_ids(job)
    payload = json.loads(job.payload_json or "{}")
    mode = str(payload.get("mode") or "")
    node_id = str(payload.get("node_id") or "")
    if mode not in ("add_child", "add_sibling"):
        raise OutlineJobError("无效的扩展模式")
    if not node_id:
        raise OutlineJobError("缺少 node_id")

    repo = OutlineRepository(db)
    node = repo.get_node(project_id, node_id)
    if node is None:
        raise OutlineJobError("目录节点不存在")

    max_depth = int(payload.get("max_depth") or 2)
    max_depth = max(1, min(5, max_depth))
    count = int(payload.get("count") or 3)
    count = max(1, min(20, count))
    user_require = str(payload.get("user_require") or "")
    catalog_style = payload.get("catalog_style")
    if catalog_style is not None:
        catalog_style = str(catalog_style).strip() or None

    flat = repo.list_flat(project_id)
    subtree_text = serialize_subtree_text(flat, node_id)
    parse_ctx = build_parse_context(db, project_id, md_limit=1600, purpose="outline")
    resolved = _resolve_llm(db, user_id, job, payload)

    messages = [
        ChatMessage(role="system", content=expand_system_prompt(max_depth=max_depth, count=count)),
        ChatMessage(
            role="user",
            content=expand_user_prompt(
                mode=mode,
                anchor_title=node.title,
                anchor_level=node.level,
                subtree_text=subtree_text,
                parse_ctx=parse_ctx,
                user_require=user_require,
                catalog_style=catalog_style,
                max_depth=max_depth,
                count=count,
            ),
        ),
    ]
    base_level = min(6, node.level + 1) if mode == "add_child" else node.level
    raw_items = _chat_json_array(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        messages=messages,
        operation="outline_ai_expand",
        max_tokens=min(2400, 400 + count * 350),
        base_level=base_level,
        result_meta={"action": mode, "node_id": node_id},
    )

    nodes = _nested_to_public_dicts(raw_items, base_level)
    if not nodes:
        raise OutlineJobError("模型返回的目录为空")

    return {
        "action": mode,
        "node_id": node_id,
        "nodes": nodes,
        "model_ref": resolved.model_ref,
    }


def handle_outline_ai_optimize(db: Session, job: Job) -> dict:
    project_id, user_id = _require_job_ids(job)
    payload = json.loads(job.payload_json or "{}")
    node_id = str(payload.get("node_id") or "")
    user_require = str(payload.get("user_require") or "").strip()
    if not node_id:
        raise OutlineJobError("缺少 node_id")
    if not user_require:
        raise OutlineJobError("优化要求不能为空")

    repo = OutlineRepository(db)
    node = repo.get_node(project_id, node_id)
    if node is None:
        raise OutlineJobError("目录节点不存在")

    catalog_style = payload.get("catalog_style")
    if catalog_style is not None:
        catalog_style = str(catalog_style).strip() or None

    flat = repo.list_flat(project_id)
    subtree_text = serialize_subtree_text(flat, node_id)
    parse_ctx = build_parse_context(db, project_id, md_limit=1600, purpose="outline")
    resolved = _resolve_llm(db, user_id, job, payload)

    messages = [
        ChatMessage(role="system", content=optimize_system_prompt()),
        ChatMessage(
            role="user",
            content=optimize_user_prompt(
                subtree_text=subtree_text,
                parse_ctx=parse_ctx,
                user_require=user_require,
                catalog_style=catalog_style,
            ),
        ),
    ]
    raw_items = _chat_json_array(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        messages=messages,
        operation="outline_ai_optimize",
        max_tokens=2200,
        base_level=node.level,
        result_meta={"action": "optimize", "node_id": node_id},
    )
    nodes = _nested_to_public_dicts(raw_items, node.level)
    if not nodes:
        raise OutlineJobError("模型返回的目录为空")

    return {
        "action": "optimize",
        "node_id": node_id,
        "nodes": nodes,
        "model_ref": resolved.model_ref,
    }


def handle_outline_ai_diff(db: Session, job: Job) -> dict:
    project_id, user_id = _require_job_ids(job)
    payload = json.loads(job.payload_json or "{}")
    raw_node_id = payload.get("node_id")
    node_id = str(raw_node_id).strip() if raw_node_id else None
    if node_id == "":
        node_id = None

    user_require = str(payload.get("user_require") or "")
    catalog_style = payload.get("catalog_style")
    if catalog_style is not None:
        catalog_style = str(catalog_style).strip() or None
    start_level = payload.get("start_level")
    if start_level is not None:
        try:
            start_level = max(1, min(6, int(start_level)))
        except (TypeError, ValueError):
            start_level = None

    repo = OutlineRepository(db)
    flat = repo.list_flat(project_id)
    if not flat:
        raise OutlineJobError("目录为空，无法差异化")

    all_l1 = node_id is None
    anchor: OutlineNode | None = None
    if all_l1:
        subtree_text = serialize_subtree_text(flat, None)
        base_level = 1
    else:
        anchor = repo.get_node(project_id, node_id)
        if anchor is None:
            raise OutlineJobError("目录节点不存在")
        subtree_text = serialize_subtree_text(flat, node_id)
        # 节点差异化返回替换子节点，level 从锚点下一级起
        base_level = min(6, anchor.level + 1)

    parse_ctx = build_parse_context(db, project_id, md_limit=1600, purpose="outline")
    resolved = _resolve_llm(db, user_id, job, payload)

    messages = [
        ChatMessage(role="system", content=diff_system_prompt(all_l1=all_l1)),
        ChatMessage(
            role="user",
            content=diff_user_prompt(
                subtree_text=subtree_text,
                parse_ctx=parse_ctx,
                user_require=user_require,
                catalog_style=catalog_style,
                start_level=start_level if start_level is not None else (anchor.level if anchor else 1),
                all_l1=all_l1,
            ),
        ),
    ]
    raw_items = _chat_json_array(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        messages=messages,
        operation="outline_ai_diff",
        max_tokens=6000 if all_l1 else 2800,
        base_level=base_level,
        result_meta={"action": "diff", "node_id": node_id},
    )
    nodes = _nested_to_public_dicts(raw_items, base_level)
    if not nodes:
        raise OutlineJobError("模型返回的目录为空")

    return {
        "action": "diff",
        "node_id": node_id,
        "nodes": nodes,
        "model_ref": resolved.model_ref,
    }
