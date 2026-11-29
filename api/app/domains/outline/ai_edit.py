"""目录 AI 扩展 / 优化 / 差异化 Job 处理器（切片 E：registry + DTO）。"""

from __future__ import annotations

import json
import logging
import time

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.progress import publish_job_progress
from app.domains.outline.ai_edit_prompts import build_ai_edit_rendered, serialize_subtree_text
from app.domains.outline.handlers import OutlineJobError, _resolve_llm
from app.domains.outline.llm_schemas import validate_ai_edit_nodes
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.stream_peek import peek_preview_items
from app.domains.plan.context import build_parse_context
from app.domains.projects.models import Project
from app.integrations.llm.base import LlmError
from app.integrations.llm.json_util import extract_json_array
from app.integrations.llm.prompts import resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError
from app.integrations.llm.structured_chat import chat_structured_stream

logger = logging.getLogger(__name__)

_AI_STREAM_MIN_SEC = 0.35


def _ai_edit_snapshot(payload: dict):
    try:
        return resolve_job_prompt_snapshot(payload, "outline.ai_edit")
    except PromptVersionUnavailableError as exc:
        raise OutlineJobError(exc.message) from exc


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


def _project_biz(db: Session, project_id: str) -> tuple[str | None, str | None, str | None]:
    project = db.get(Project, project_id)
    if project is None:
        return None, None, None
    return (
        getattr(project, "biz_type", None),
        getattr(project, "biz_subtype", None),
        getattr(project, "biz_detail", None),
    )


def _chat_json_array(
    *,
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    user_id: str,
    project_id: str,
    resolved,
    messages: list,
    operation: str,
    max_tokens: int | None = None,
    temperature: float | None = None,
    base_level: int = 1,
    result_meta: dict | None = None,
    prompt_key: str | None = None,
    prompt_version: str | None = None,
    rendered_prompt_hash: str | None = None,
    input_chars: int | None = None,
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
        from app.domains.jobs.progress import merge_job_snapshot

        merge_job_snapshot(
            db,
            job,
            claim,
            stream=operation,
            nodes=nodes,
            item_count=last_item_n,
            **{k: v for k, v in meta.items() if k not in ("partial",)},
        )

    try:
        llm_out = chat_structured_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            protocol=resolved.protocol,
            max_tokens=max_tokens,
            temperature=temperature if temperature is not None else 0.2,
            on_delta=_on_delta,
            want_json=True,
            disable_thinking=True,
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
            prompt_key=prompt_key,
            prompt_version=prompt_version,
            rendered_prompt_hash=rendered_prompt_hash,
            input_chars=input_chars,
            requested_max_tokens=max_tokens,
        )
        raise OutlineJobError(exc.message) from exc

    if (llm_out.finish_reason or "").strip().lower() == "length":
        raise OutlineJobError("模型输出被截断（finish_reason=length），目录编辑结果未发布")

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
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        prompt_key=prompt_key,
        prompt_version=prompt_version,
        rendered_prompt_hash=rendered_prompt_hash,
        input_chars=input_chars,
        output_chars=len(raw or ""),
        requested_max_tokens=max_tokens,
        finish_reason=llm_out.finish_reason,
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


def handle_outline_ai_expand(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id, user_id = _require_job_ids(job)
    payload = json.loads(job.payload_json or "{}")
    snapshot = _ai_edit_snapshot(payload)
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
    biz_type, biz_subtype, biz_detail = _project_biz(db, project_id)
    if not snapshot.resolved_at_execution:
        if snapshot.biz_type is not None:
            biz_type = snapshot.biz_type
        if snapshot.biz_subtype is not None:
            biz_subtype = snapshot.biz_subtype
        if snapshot.biz_detail is not None:
            biz_detail = snapshot.biz_detail

    action_label = "子节点（挂在锚点下）" if mode == "add_child" else "同级节点（插在锚点之后）"
    require = (
        f"操作：增加{action_label}。\n锚点标题：{node.title}\n锚点层级：L{node.level}\n"
        f"{user_require}"
    )
    rendered = build_ai_edit_rendered(
        action="expand",
        outline_scope=subtree_text or "（空）",
        outline_basis=parse_ctx,
        user_require=require,
        catalog_style=catalog_style,
        count=count,
        max_depth=max_depth,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        version=snapshot.version,
    )
    base_level = min(6, node.level + 1) if mode == "add_child" else node.level
    raw_items = _chat_json_array(
        db=db,
        job=job,
        claim=claim,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        messages=list(rendered.messages),
        operation="outline_ai_expand",
        max_tokens=rendered.max_tokens,
        temperature=rendered.temperature,
        base_level=base_level,
        result_meta={"action": mode, "node_id": node_id},
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
    )
    try:
        validated = validate_ai_edit_nodes(raw_items, action="expand", count=count)
    except ValueError as exc:
        raise OutlineJobError(str(exc)) from exc
    nodes = _nested_to_public_dicts(
        [n.model_dump() for n in validated], base_level
    )
    if not nodes:
        raise OutlineJobError("模型返回的目录为空")

    return {
        "action": mode,
        "node_id": node_id,
        "nodes": nodes,
        "model_ref": resolved.model_ref,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
    }


def handle_outline_ai_optimize(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id, user_id = _require_job_ids(job)
    payload = json.loads(job.payload_json or "{}")
    snapshot = _ai_edit_snapshot(payload)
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
    biz_type, biz_subtype, biz_detail = _project_biz(db, project_id)
    if not snapshot.resolved_at_execution:
        if snapshot.biz_type is not None:
            biz_type = snapshot.biz_type
        if snapshot.biz_subtype is not None:
            biz_subtype = snapshot.biz_subtype
        if snapshot.biz_detail is not None:
            biz_detail = snapshot.biz_detail

    rendered = build_ai_edit_rendered(
        action="optimize",
        outline_scope=subtree_text or "（空）",
        outline_basis=parse_ctx,
        user_require=user_require,
        catalog_style=catalog_style,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        version=snapshot.version,
    )
    raw_items = _chat_json_array(
        db=db,
        job=job,
        claim=claim,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        messages=list(rendered.messages),
        operation="outline_ai_optimize",
        max_tokens=rendered.max_tokens,
        temperature=rendered.temperature,
        base_level=node.level,
        result_meta={"action": "optimize", "node_id": node_id},
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
    )
    try:
        validated = validate_ai_edit_nodes(raw_items, action="optimize")
    except ValueError as exc:
        raise OutlineJobError(str(exc)) from exc
    nodes = _nested_to_public_dicts(
        [n.model_dump() for n in validated], node.level
    )
    if not nodes:
        raise OutlineJobError("模型返回的目录为空")

    return {
        "action": "optimize",
        "node_id": node_id,
        "nodes": nodes,
        "model_ref": resolved.model_ref,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
    }


def handle_outline_ai_diff(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id, user_id = _require_job_ids(job)
    payload = json.loads(job.payload_json or "{}")
    snapshot = _ai_edit_snapshot(payload)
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
    # 整本一级章超过 60 节点时按一级章分批提示（不发起 6000 tokens 大树）
    if all_l1 and len([n for n in flat if n.level == 1]) > 60:
        raise OutlineJobError(
            "一级章过多（>60），请按一级章分批差异化，勿一次请求整本大树"
        )

    anchor: OutlineNode | None = None
    if all_l1:
        subtree_text = serialize_subtree_text(flat, None)
        base_level = 1
    else:
        anchor = repo.get_node(project_id, node_id)
        if anchor is None:
            raise OutlineJobError("目录节点不存在")
        subtree_text = serialize_subtree_text(flat, node_id)
        base_level = min(6, anchor.level + 1)

    parse_ctx = build_parse_context(db, project_id, md_limit=1600, purpose="outline")
    resolved = _resolve_llm(db, user_id, job, payload)
    biz_type, biz_subtype, biz_detail = _project_biz(db, project_id)
    if not snapshot.resolved_at_execution:
        if snapshot.biz_type is not None:
            biz_type = snapshot.biz_type
        if snapshot.biz_subtype is not None:
            biz_subtype = snapshot.biz_subtype
        if snapshot.biz_detail is not None:
            biz_detail = snapshot.biz_detail

    scope = "全部一级章节" if all_l1 else "指定节点子树"
    require = f"范围：{scope}。"
    if start_level is not None:
        require += f"差异化起始层级：L{start_level}。"
    elif anchor is not None:
        require += f"差异化起始层级：L{anchor.level}。"
    require += f"\n{user_require.strip() or '（无额外要求：突出项目特征与可落地表述）'}"

    rendered = build_ai_edit_rendered(
        action="differentiate",
        outline_scope=subtree_text or "（空）",
        outline_basis=parse_ctx,
        user_require=require,
        catalog_style=catalog_style,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        all_l1=all_l1,
        version=snapshot.version,
    )
    raw_items = _chat_json_array(
        db=db,
        job=job,
        claim=claim,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        messages=list(rendered.messages),
        operation="outline_ai_diff",
        max_tokens=rendered.max_tokens,
        temperature=rendered.temperature,
        base_level=base_level,
        result_meta={"action": "diff", "node_id": node_id},
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
    )
    try:
        validated = validate_ai_edit_nodes(raw_items, action="differentiate")
    except ValueError as exc:
        raise OutlineJobError(str(exc)) from exc
    nodes = _nested_to_public_dicts(
        [n.model_dump() for n in validated], base_level
    )
    if not nodes:
        raise OutlineJobError("模型返回的目录为空")

    return {
        "action": "diff",
        "node_id": node_id,
        "nodes": nodes,
        "model_ref": resolved.model_ref,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
    }
