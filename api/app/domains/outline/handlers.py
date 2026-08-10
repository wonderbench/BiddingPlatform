"""目录 Job 处理器。"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context import (
    build_parse_context,
    chapter_preview_system_prompt,
    chapter_preview_user_prompt,
    directions_system_prompt,
    directions_user_prompt,
    format_directions_block,
    load_catalog_basis,
    outline_user_prompt,
)
from app.domains.plan.models import WritingPlan
from app.domains.plan.prompt_inputs import (
    build_directions_prompt_inputs,
    build_outline_prompt_inputs,
    load_project_biz,
)
from app.domains.outline.direction_structure import (
    direction_content_is_structured,
    structure_retry_hint,
)
from app.domains.outline.errors import OutlineGenerateError, OutlineNotFoundError
from app.domains.outline.llm_schemas import DirectionsLlmOutput, OutlineLlmOutput
from app.domains.outline.models import OutlineDirection, OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.service import OutlineService
from app.domains.outline.stream_peek import (
    peek_direction_content,
    peek_preview_items,
)
from app.domains.outline.tree import (
    nodes_from_llm_items,
    nodes_from_llm_text,
    nodes_from_outline_dto,
)
from app.domains.jobs.progress import merge_job_snapshot
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError, LlmResult, LlmUsage
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import (
    extract_and_validate_object,
    extract_json_array,
    reject_if_finish_length,
)
from app.domains.outline.basis_coverage import assert_basis_chapter_coverage
from app.integrations.llm.prompts import resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError
from app.integrations.llm.prompts.outline import (
    allocate_batch_node_budgets,
    direction_char_budget,
    direction_char_budget_for_titles,
    is_priority_direction_chapter,
    node_count_budget,
    render_outline_directions,
    render_outline_generate,
    render_outline_preview,
    theme_block_budget,
    theme_block_budget_for_titles,
)
from app.integrations.llm.prompts import RenderedPrompt
from app.integrations.llm.structured_chat import chat_structured_stream

logger = logging.getLogger(__name__)

# 弹窗流式：阈值低于写章，优先首字可见
_DIR_STREAM_MIN_CHARS = 48
_DIR_STREAM_MIN_SEC = 0.25
_PREVIEW_STREAM_MIN_SEC = 0.35


class OutlineJobError(Exception):
    """目录 Job 业务失败。retryable=False 表示确定性错误（如 finish_length），勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _pack_direction_batches(drafts: list[_DraftDirection]) -> list[list[_DraftDirection]]:
    """按文档顺序分批：重点章 1–2/批，轻章 3/批；不与异档混批。"""
    batches: list[list[_DraftDirection]] = []
    cur: list[_DraftDirection] = []
    cur_priority: bool | None = None
    for d in drafts:
        pri = is_priority_direction_chapter(d.title or "")
        limit = 2 if pri else 3
        if cur and (cur_priority != pri or len(cur) >= (2 if cur_priority else 3)):
            batches.append(cur)
            cur = []
            cur_priority = None
        cur.append(d)
        cur_priority = pri
        if len(cur) >= limit:
            batches.append(cur)
            cur = []
            cur_priority = None
    if cur:
        batches.append(cur)
    return batches


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _invoke_directions_llm(
    *,
    rendered: RenderedPrompt,
    resolved,
    should_abort=None,
) -> LlmResult:
    """纯 HTTP 调用，可供线程池并行；不触碰主线程 DB Session。"""
    return chat_structured_stream(
        messages=list(rendered.messages),
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        temperature=rendered.temperature,
        max_tokens=rendered.max_tokens,
        on_delta=None,
        should_abort=should_abort,
        want_json=True,
        disable_thinking=True,
    )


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
        temperature=rendered.temperature,
        max_tokens=rendered.max_tokens,
        on_delta=None,
        should_abort=should_abort,
        want_json=True,
        disable_thinking=True,
    )


def _prepare_directions_batch_render(
    db: Session,
    project_id: str,
    *,
    chapters: list[tuple[str, str]],
    plan_text: str,
    user_requirements: str = "",
    prompt_version: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
) -> tuple:
    """主线程装配上下文与 RenderedPrompt。返回 (DirectionsPromptInputs, RenderedPrompt)。"""
    inputs = build_directions_prompt_inputs(
        db, project_id, chapters=chapters, plan_text=plan_text
    )
    d_min, d_max = direction_char_budget_for_titles([t for _, t in chapters])
    t_min, t_max = theme_block_budget_for_titles([t for _, t in chapters])
    rendered = render_outline_directions(
        chapters_payload=inputs.chapters_payload,
        plan_excerpt=inputs.plan_excerpt,
        relevant_context=inputs.relevant_context,
        user_requirements=user_requirements,
        chapter_count=len(chapters),
        direction_chars_min=d_min,
        direction_chars_max=d_max,
        theme_blocks_min=t_min,
        theme_blocks_max=t_max,
        biz_type=biz_type if biz_type is not None else inputs.biz.biz_type,
        biz_subtype=biz_subtype if biz_subtype is not None else inputs.biz.biz_subtype,
        biz_detail=biz_detail if biz_detail is not None else inputs.biz.biz_detail,
        version=prompt_version,
    )
    if inputs.context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    return inputs, rendered


@dataclass
class _DraftDirection:
    """编写方向草稿（不入 Session，直至成功发布）。"""

    id: str
    sort: int
    title: str
    content_md: str = ""
    catalog_style: str | None = None
    catalog_level: int | None = None
    extra_require: str | None = None
    # 与 L1 OutlineNode 稳定绑定；草稿创建时分配
    chapter_key: str | None = None


def _checkpoint(db: Session, job: Job, claim: ExecutionClaim, **fields: object) -> None:
    """合并写入 Job.result 完整累计快照；单调递增 snapshot_seq。"""
    merge_job_snapshot(db, job, claim, **fields)


def _raise_if_cancelled(db: Session, job: Job) -> None:
    """取消协作：retryable=True，Worker 走 mark_cancelled。"""
    db.refresh(job)
    if job.cancel_requested:
        raise OutlineJobError("用户取消", retryable=True)


def _make_stream_abort(db: Session, job: Job, *, min_interval_sec: float = 0.35):
    """同 Session 节流探测 cancel_requested，供流式 should_abort。"""
    last_check = 0.0

    def should_abort() -> bool:
        nonlocal last_check
        now = time.monotonic()
        if now - last_check < min_interval_sec:
            return False
        last_check = now
        db.refresh(job)
        return bool(job.cancel_requested)

    return should_abort


def _make_job_id_abort(job_id: str, *, min_interval_sec: float = 0.5):
    """独立短会话探测取消，供线程池内 HTTP 使用（勿复用主线程 Session）。"""
    last_check = 0.0

    def should_abort() -> bool:
        nonlocal last_check
        now = time.monotonic()
        if now - last_check < min_interval_sec:
            return False
        last_check = now
        from app.core.db import get_session_factory

        session = get_session_factory()()
        try:
            row = session.get(Job, job_id)
            return bool(row and row.cancel_requested)
        finally:
            session.close()

    return should_abort


def _direction_draft_dict(d: _DraftDirection) -> dict:
    return {
        "id": d.id,
        "sort": d.sort,
        "title": d.title,
        "content_md": d.content_md or "",
        "catalog_style": d.catalog_style,
        "catalog_level": d.catalog_level,
        "extra_require": d.extra_require,
        "chapter_key": d.chapter_key,
    }


def _drafts_from_dicts(rows: list[dict]) -> list[_DraftDirection]:
    out: list[_DraftDirection] = []
    for idx, raw in enumerate(rows):
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        raw_key = raw.get("chapter_key")
        chapter_key = str(raw_key).strip() if raw_key else ""
        out.append(
            _DraftDirection(
                id=str(raw.get("id") or uuid4()),
                sort=int(raw.get("sort") if raw.get("sort") is not None else idx),
                title=title,
                content_md=str(raw.get("content_md") or ""),
                catalog_style=(str(raw["catalog_style"]).strip() or None)
                if raw.get("catalog_style") is not None
                else None,
                catalog_level=int(raw["catalog_level"])
                if raw.get("catalog_level") is not None
                else None,
                extra_require=(str(raw["extra_require"]).strip() or None)
                if raw.get("extra_require") is not None
                else None,
                chapter_key=chapter_key or str(uuid4()),
            )
        )
    return out


def _directions_from_drafts(project_id: str, drafts: list[_DraftDirection]) -> list[OutlineDirection]:
    return [
        OutlineDirection(
            id=d.id,
            project_id=project_id,
            sort=d.sort,
            title=d.title,
            content_md=d.content_md or "",
            catalog_style=d.catalog_style,
            catalog_level=d.catalog_level,
            extra_require=d.extra_require,
            chapter_key=d.chapter_key or str(uuid4()),
        )
        for d in drafts
    ]


def _node_to_draft(n: OutlineNode) -> dict:
    refs = OutlineRepository.loads_score_refs(n.score_refs_json) or []
    return {
        "id": n.id,
        "node_key": n.id,
        "parent_id": n.parent_id,
        "parent_key": n.parent_id,
        "title": n.title,
        "level": n.level,
        "target_words": n.target_words,
        "word_length_basis": n.word_length_basis,
        "sort": n.sort,
        "chapter_key": getattr(n, "chapter_key", None),
        "score_refs": list(refs),
        "score_refs_json": n.score_refs_json,
        "write_meta_json": n.write_meta_json,
        "knowledge_mode": getattr(n, "knowledge_mode", None) or "inherit",
    }


def _draft_nodes_as_merged_raw(drafts: list) -> list[dict]:
    """将 Job.result.draft_nodes 转为可合并的 node_key 树条目。"""
    out: list[dict] = []
    for raw in drafts:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        nk = str(raw.get("node_key") or raw.get("id") or "").strip()
        if not title or not nk:
            continue
        parent_raw = raw.get("parent_key")
        if parent_raw is None:
            parent_raw = raw.get("parent_id")
        parent_key = str(parent_raw).strip() if parent_raw not in (None, "") else None
        refs = raw.get("score_refs")
        if not isinstance(refs, list):
            refs = OutlineRepository.loads_score_refs(str(raw.get("score_refs_json") or "")) or []
        ck = raw.get("chapter_key")
        out.append(
            {
                "node_key": nk,
                "parent_key": parent_key,
                "title": title,
                "level": int(raw.get("level") or 1),
                "chapter_key": str(ck).strip() if ck else None,
                "score_refs": [str(x).strip() for x in refs if str(x).strip()],
            }
        )
    return out


def _l1_titles_from_merged_raw(merged: list[dict]) -> set[str]:
    return {
        str(n.get("title") or "").strip()
        for n in merged
        if int(n.get("level") or 0) == 1 and str(n.get("title") or "").strip()
    }


def _filter_merged_raw_for_l1_titles(merged: list[dict], titles: set[str]) -> list[dict]:
    """保留指定一级标题及其子树（按 parent_key 追溯根，保持原序）。"""
    if not merged or not titles:
        return []
    keep_roots = {
        str(n.get("node_key") or "")
        for n in merged
        if int(n.get("level") or 0) == 1 and str(n.get("title") or "").strip() in titles
    }
    if not keep_roots:
        return []
    by_key = {
        str(n.get("node_key") or ""): n
        for n in merged
        if str(n.get("node_key") or "").strip()
    }

    def root_of(nk: str) -> str:
        seen: set[str] = set()
        cur = nk
        while cur and cur not in seen:
            seen.add(cur)
            node = by_key.get(cur)
            if node is None:
                return cur
            if int(node.get("level") or 0) == 1 or not node.get("parent_key"):
                return cur
            cur = str(node.get("parent_key") or "").strip()
        return nk

    return [
        n
        for n in merged
        if root_of(str(n.get("node_key") or "").strip()) in keep_roots
    ]


def _outline_drafts_cover_chapters(drafts: list, top_chapters: list[str]) -> bool:
    """草稿是否已覆盖全部一级章（按标题）。"""
    titles = [str(c).strip() for c in top_chapters if str(c).strip()]
    if not titles:
        return False
    merged = _draft_nodes_as_merged_raw(drafts)
    have = _l1_titles_from_merged_raw(merged)
    return all(t in have for t in titles)


def _nodes_from_drafts(project_id: str, drafts: list[dict]) -> list[OutlineNode]:
    nodes: list[OutlineNode] = []
    for idx, raw in enumerate(drafts):
        if not isinstance(raw, dict):
            continue
        raw_key = raw.get("chapter_key")
        chapter_key = str(raw_key).strip() if raw_key else None
        nodes.append(
            OutlineNode(
                id=str(raw.get("id") or uuid4()),
                project_id=project_id,
                parent_id=raw.get("parent_id"),
                title=str(raw.get("title") or "").strip() or f"节点{idx + 1}",
                level=int(raw.get("level") or 1),
                target_words=int(raw.get("target_words") or 0),
                word_length_basis=raw.get("word_length_basis"),
                sort=int(raw.get("sort") if raw.get("sort") is not None else idx),
                chapter_key=chapter_key or None,
                score_refs_json=raw.get("score_refs_json"),
                write_meta_json=raw.get("write_meta_json"),
                knowledge_mode=str(raw.get("knowledge_mode") or "inherit"),
            )
        )
    return nodes


def _apply_l1_chapter_keys_from_allowlist(
    nodes: list[OutlineNode],
    expected_pairs: list[tuple[str, str]],
) -> None:
    """将已校验的有序 (chapter_key, title) 写入 L1 节点；禁止集合对调/标题猜绑。"""
    pairs = [(str(k).strip(), str(t).strip()) for k, t in expected_pairs if str(k).strip()]
    l1_nodes = [n for n in nodes if int(getattr(n, "level", 0) or 0) == 1]
    if not l1_nodes:
        raise OutlineJobError("目录缺少一级节点，无法绑定 chapter_key")
    if len(l1_nodes) != len(pairs):
        raise OutlineJobError(
            f"一级节点数与 chapter_key 数不一致：节点 {len(l1_nodes)}，key {len(pairs)}"
        )
    for node, (ck, title) in zip(l1_nodes, pairs):
        got_key = (getattr(node, "chapter_key", None) or "").strip()
        if got_key and got_key != ck:
            raise OutlineJobError(
                f"一级 chapter_key 与顺序不符：期望 {ck}，实际 {got_key}"
            )
        if title and (node.title or "").strip() != title:
            raise OutlineJobError(
                f"一级 title 与 chapter_key 不符：期望 {title}，实际 {node.title}"
            )
        node.chapter_key = ck


def _direction_key_title_pairs(drafts: list) -> list[tuple[str, str]]:
    """有序 (chapter_key, title)，供 Prompt allowlist 与 L1 校验。"""
    out: list[tuple[str, str]] = []
    for d in drafts:
        ck = (getattr(d, "chapter_key", None) or "").strip()
        title = (getattr(d, "title", None) or "").strip()
        if ck and title:
            out.append((ck, title))
    return out


def _init_direction_drafts(
    payload: dict,
    repo: OutlineRepository,
    project_id: str,
    *,
    prior_drafts: list[dict] | None = None,
) -> list[_DraftDirection]:
    """从 payload.chapter_titles 建草稿；Job 重试时回填已有结构化方向，避免整段重跑。

    prior_drafts 来自 Job.result.draft_directions；按标题（其次 sort）对齐复用。
    """
    titles_raw = payload.get("chapter_titles")
    if isinstance(titles_raw, list) and titles_raw:
        prior_by_title: dict[str, dict] = {}
        prior_by_sort: dict[int, dict] = {}
        if isinstance(prior_drafts, list):
            for raw in prior_drafts:
                if not isinstance(raw, dict):
                    continue
                title = str(raw.get("title") or "").strip()
                if title and title not in prior_by_title:
                    prior_by_title[title] = raw
                if raw.get("sort") is not None:
                    try:
                        prior_by_sort[int(raw["sort"])] = raw
                    except (TypeError, ValueError):
                        pass
        drafts: list[_DraftDirection] = []
        for idx, title in enumerate(titles_raw):
            text = str(title).strip()
            if not text:
                continue
            prev = prior_by_title.get(text) or prior_by_sort.get(idx)
            content = str((prev or {}).get("content_md") or "")
            raw_key = (prev or {}).get("chapter_key")
            chapter_key = str(raw_key).strip() if raw_key else ""
            drafts.append(
                _DraftDirection(
                    id=str((prev or {}).get("id") or uuid4()),
                    sort=idx,
                    title=text[:200],
                    content_md=content,
                    catalog_style=(
                        str(prev["catalog_style"]).strip() or None
                        if prev and prev.get("catalog_style") is not None
                        else None
                    ),
                    catalog_level=(
                        int(prev["catalog_level"])
                        if prev and prev.get("catalog_level") is not None
                        else None
                    ),
                    extra_require=(
                        str(prev["extra_require"]).strip() or None
                        if prev and prev.get("extra_require") is not None
                        else None
                    ),
                    chapter_key=chapter_key or str(uuid4()),
                )
            )
        if drafts:
            return drafts
    formal = repo.list_directions(project_id)
    if not formal:
        raise OutlineJobError("编写方向未初始化，请先触发生成")
    return [
        _DraftDirection(
            id=row.id,
            sort=row.sort,
            title=row.title,
            content_md=row.content_md or "",
            catalog_style=row.catalog_style,
            catalog_level=row.catalog_level,
            extra_require=row.extra_require,
            chapter_key=getattr(row, "chapter_key", None) or str(uuid4()),
        )
        for row in formal
    ]


def _read_job_result_dict(job: Job) -> dict:
    try:
        parsed = json.loads(job.result_json or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _draft_directions_all_structured(rows: list) -> bool:
    if not rows:
        return False
    for raw in rows:
        if isinstance(raw, _DraftDirection):
            text = raw.content_md or ""
        elif isinstance(raw, dict):
            text = str(raw.get("content_md") or "")
        else:
            return False
        if not (text.strip() and direction_content_is_structured(text)):
            return False
    return True


def _effective_payload(payload: dict, prompt_snapshot_override: dict | None) -> dict:
    if prompt_snapshot_override is None:
        return payload
    merged = dict(payload)
    merged["prompt_snapshot"] = prompt_snapshot_override
    return merged


def _biz_from_snapshot(snapshot, fallback) -> tuple[str | None, str | None, str | None]:
    """快照有行业字段则用之，否则回退当前项目。"""
    if snapshot.resolved_at_execution:
        return fallback.biz_type, fallback.biz_subtype, fallback.biz_detail
    return (
        snapshot.biz_type if snapshot.biz_type is not None else fallback.biz_type,
        snapshot.biz_subtype if snapshot.biz_subtype is not None else fallback.biz_subtype,
        snapshot.biz_detail if snapshot.biz_detail is not None else fallback.biz_detail,
    )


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
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    score_catalog: str = "",
    hard_facts: str = "",
    context_truncated: bool = False,
    version: str | None = None,
) -> RenderedPrompt:
    """按目录依据模式装配 RenderedPrompt（outline.generate）。"""
    effective = basis_mode if (basis_mode == "score" or catalog) else "score"
    max_level = catalog_level if catalog_level is not None else 4
    chapters = catalog_chapters or catalog or []
    chapter_n = len([c for c in chapters if str(c).strip()])
    rendered = render_outline_generate(
        catalog_basis=parse_ctx if "目录依据" in (parse_ctx or "") else (
            f"目录依据模式：{effective}\n" + "\n".join(f"- {c}" for c in catalog)
        ),
        directions=directions_block or "（无）",
        plan_excerpt=plan_text,
        score_catalog=score_catalog or parse_ctx,
        hard_facts=hard_facts or "（无）",
        basis_mode=effective,
        catalog_style=catalog_style or "通用",
        target_depth=max_level,
        chapter_count=chapter_n or max(1, len(catalog) or 8),
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
        version=version,
    )
    if context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    return rendered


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
    directions: list,
    raw_items: list[dict],
) -> int:
    """仅按 chapter_key（兼容 chapter_id）匹配；禁止下标猜绑身份。"""
    by_key = {
        str(x.get("chapter_key") or x.get("chapter_id") or "").strip(): str(
            x.get("content") or x.get("content_md") or ""
        ).strip()
        for x in raw_items
        if str(x.get("chapter_key") or x.get("chapter_id") or "").strip()
    }
    updated = 0
    for row in directions:
        row_key = str(getattr(row, "chapter_key", "") or "").strip()
        content = by_key.get(row_key, "") if row_key else ""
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
    claim: ExecutionClaim,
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
    """单章编写方向一次 LLM 调用；走 outline.directions v2。"""
    # 回传服务端 chapter_key；无 key 时才退回 direction_id
    direction_row = None
    if direction_id:
        direction_row = OutlineRepository(db).get_direction(project_id, direction_id)
    cid = (
        (getattr(direction_row, "chapter_key", None) or "").strip()
        if direction_row is not None
        else ""
    ) or (direction_id or "ch1")
    inputs = build_directions_prompt_inputs(
        db,
        project_id,
        chapters=[(cid, chapter_title)],
        plan_text=plan_text,
    )
    extra = (extra_require or "").strip()
    if current_content:
        extra = (extra + "\n" if extra else "") + f"当前编写方向参考：\n{(current_content or '')[:700]}"
    d_min, d_max = direction_char_budget(chapter_title)
    t_min, t_max = theme_block_budget(chapter_title)
    rendered = render_outline_directions(
        chapters_payload=inputs.chapters_payload,
        plan_excerpt=inputs.plan_excerpt,
        relevant_context=inputs.relevant_context or parse_ctx,
        user_requirements=extra,
        chapter_count=1,
        direction_chars_min=d_min,
        direction_chars_max=d_max,
        theme_blocks_min=t_min,
        theme_blocks_max=t_max,
        biz_type=inputs.biz.biz_type,
        biz_subtype=inputs.biz.biz_subtype,
        biz_detail=inputs.biz.biz_detail,
    )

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
        merge_job_snapshot(
            db,
            job,
            claim,
            stream=operation,
            direction_id=direction_id,
            chars=len(body),
            stream_text=body[-800:] if len(body) > 800 else body,
        )

    try:
        # 编写方向为 JSON 结构化输出，走能力感知入口（关 thinking + json_object）
        llm_out = chat_structured_stream(
            messages=list(rendered.messages),
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_on_delta,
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
            operation=operation,
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
        )
        raise OutlineJobError(exc.message) from exc

    actor = db.get(User, user_id)
    try:
        reject_if_finish_length(llm_out, kind="编写方向")
        dto = extract_and_validate_object(raw or "", model=DirectionsLlmOutput, kind="编写方向")
        dto.assert_matches_chapters([(cid, chapter_title)])
        content = dto.items[0].content.strip()
    except (LlmError, ValueError, IndexError) as exc:
        # 有服务端 key 时禁止非结构化/下标回退，避免错章写入
        raise OutlineJobError(str(exc) if not isinstance(exc, LlmError) else exc.message) from exc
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
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        finish_reason=llm_out.finish_reason,
        industry_profile=rendered.industry_profile_version,
    )

    if not content:
        raise OutlineJobError("模型未返回编写方向正文")
    return content


def _generate_direction_content_with_retry(
    *,
    db: Session,
    job: Job,
    claim: ExecutionClaim,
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
    """生成单章方向；结构不合格时带 structure_retry_hint 再试一次。"""
    content = _llm_direction_content(
        db=db,
        job=job,
        claim=claim,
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

    hint = structure_retry_hint(chapter_title)
    retry_extra = hint
    if extra_require and extra_require.strip():
        retry_extra = f"{extra_require.strip()}\n{hint}"
    logger.info(
        "direction structure weak, retry once project=%s title=%s",
        project_id,
        chapter_title[:40],
    )
    try:
        return _llm_direction_content(
            db=db,
            job=job,
            claim=claim,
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


def handle_gen_outline_direction_one(db: Session, job: Job, claim: ExecutionClaim) -> dict:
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
    # 正式 content_md 保留至成功发布；流式走 Job 进度，失败不擦旧文
    prior = direction.content_md or ""
    content = _generate_direction_content_with_retry(
        db=db,
        job=job,
        claim=claim,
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

    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        raise OutlineJobError(exc.message) from exc
    direction.content_md = content
    db.commit()
    return {
        "project_id": project_id,
        "direction_id": direction_id,
        "model_ref": resolved.model_ref,
        "structured": direction_content_is_structured(content),
        "formal_published": True,
    }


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


def _llm_directions_batch(
    *,
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    user_id: str,
    project_id: str,
    resolved,
    chapters: list[tuple[str, str]],
    plan_text: str,
    operation: str,
    direction_rows: list | None = None,
    all_drafts: list[_DraftDirection] | None = None,
    user_requirements: str = "",
    prompt_version: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
    allow_stream: bool = True,
) -> list[dict]:
    """一次生成多章编写方向（小批量）；输出 DirectionsLlmOutput。流式只写 checkpoint。"""
    inputs, rendered = _prepare_directions_batch_render(
        db,
        project_id,
        chapters=chapters,
        plan_text=plan_text,
        user_requirements=user_requirements,
        prompt_version=prompt_version,
        biz_type=biz_type,
        biz_subtype=biz_subtype,
        biz_detail=biz_detail,
    )

    last_item_n = 0
    last_commit_at = 0.0
    rows = direction_rows or []
    checkpoint_source = all_drafts if all_drafts is not None else rows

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
        last_item_n = len(items)
        last_commit_at = now
        # 草稿进度入 Job.result，勿写正式 OutlineDirection
        draft_payload = (
            [_direction_draft_dict(d) for d in checkpoint_source]
            if checkpoint_source and hasattr(checkpoint_source[0], "content_md")
            else []
        )
        _checkpoint(
            db,
            job,
            claim,
            stream="directions_batch",
            item_count=last_item_n,
            chapter_titles=[getattr(d, "title", "") for d in rows[:last_item_n]],
            draft_directions=draft_payload,
        )

    try:
        llm_out = chat_structured_stream(
            messages=list(rendered.messages),
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_on_batch_delta if (allow_stream and rows) else None,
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
            operation=operation,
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

    return _finalize_directions_llm_result(
        db=db,
        job=job,
        user_id=user_id,
        project_id=project_id,
        resolved=resolved,
        operation=operation,
        rendered=rendered,
        inputs=inputs,
        llm_out=llm_out,
        raw=raw,
    )


def _finalize_directions_llm_result(
    *,
    db: Session,
    job: Job,
    user_id: str,
    project_id: str,
    resolved,
    operation: str,
    rendered: RenderedPrompt,
    inputs,
    llm_out: LlmResult,
    raw: str | None,
) -> list[dict]:
    """校验方向 JSON 并记账；供串行与并行路径复用。"""
    actor = db.get(User, user_id)
    try:
        reject_if_finish_length(llm_out, kind="编写方向")
    except LlmError as exc:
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
            error_code="finish_length",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(raw or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            context_truncated=rendered.context_truncated,
        )
        raise OutlineJobError(exc.message, retryable=False) from exc

    try:
        dto = extract_and_validate_object(raw or "", model=DirectionsLlmOutput, kind="编写方向")
        dto.assert_matches_chapters(inputs.expected)
        items = [x.model_dump() for x in dto.items]
        validation_status = "passed"
    except (LlmError, ValueError) as exc:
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
            error_code="validation",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            finish_reason=llm_out.finish_reason,
            validation_status="failed",
        )
        raise OutlineJobError(str(exc)) from exc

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
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(raw or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        validation_status=validation_status,
        industry_profile=rendered.industry_profile_version,
    )
    return items


def handle_gen_outline_directions(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    *,
    publish: bool = True,
    prompt_snapshot_override: dict | None = None,
) -> dict:
    """批量编写方向：草稿累积于 Job.result；仅成功且 publish=True 时替换正式表。"""
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if not user_id:
        raise OutlineJobError("Job 缺少 user_id")

    repo = OutlineRepository(db)
    payload = json.loads(job.payload_json or "{}")
    prior = _read_job_result_dict(job).get("draft_directions")
    drafts = _init_direction_drafts(
        payload,
        repo,
        project_id,
        prior_drafts=prior if isinstance(prior, list) else None,
    )

    effective = _effective_payload(payload, prompt_snapshot_override)
    try:
        snapshot = resolve_job_prompt_snapshot(effective, "outline.directions")
    except PromptVersionUnavailableError as exc:
        raise OutlineJobError(exc.message) from exc
    resolved = _resolve_llm(db, user_id, job, payload)

    plan = db.get(WritingPlan, project_id)
    plan_text = plan.content_md if plan and plan.content_md else "（尚无写作规划。）"
    parse_ctx = build_parse_context(db, project_id, md_limit=1800, purpose="directions")
    biz = load_project_biz(db, project_id)
    biz_type, biz_subtype, biz_detail = _biz_from_snapshot(snapshot, biz)

    _checkpoint(
        db,
        job,
        claim,
        stream="gen_outline_directions",
        draft_directions=[_direction_draft_dict(d) for d in drafts],
        phase="started",
    )

    count = 0
    structured_n = 0
    pending_chunks: list[list[_DraftDirection]] = []
    for raw_chunk in _pack_direction_batches(drafts):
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
        if chunk:
            pending_chunks.append(chunk)

    def _fallback_chunk_serial(chunk: list[_DraftDirection]) -> None:
        for direction in chunk:
            direction.content_md = _generate_direction_content_with_retry(
                db=db,
                job=job,
                claim=claim,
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

    def _repair_and_tally(chunk: list[_DraftDirection]) -> None:
        nonlocal count, structured_n
        for direction in chunk:
            content = (direction.content_md or "").strip()
            if not content or not direction_content_is_structured(content):
                direction.content_md = _generate_direction_content_with_retry(
                    db=db,
                    job=job,
                    claim=claim,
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

    parallelism = _llm_job_parallelism()
    use_parallel = parallelism > 1 and len(pending_chunks) > 1

    if not use_parallel:
        for chunk in pending_chunks:
            _raise_if_cancelled(db, job)
            chapter_pairs = [((d.chapter_key or d.id), d.title) for d in chunk]
            try:
                raw_items = _llm_directions_batch(
                    db=db,
                    job=job,
                    claim=claim,
                    user_id=user_id,
                    project_id=project_id,
                    resolved=resolved,
                    chapters=chapter_pairs,
                    plan_text=plan_text,
                    operation="gen_outline_directions_batch",
                    direction_rows=chunk,
                    all_drafts=drafts,
                    prompt_version=snapshot.version,
                    biz_type=biz_type,
                    biz_subtype=biz_subtype,
                    biz_detail=biz_detail,
                    allow_stream=True,
                )
                _apply_directions_llm(chunk, raw_items)
            except OutlineJobError as exc:
                if "用户取消" in (exc.message or ""):
                    raise
                logger.warning(
                    "directions batch failed, fallback serial project=%s titles=%s",
                    project_id,
                    [d.title for d in chunk],
                )
                _fallback_chunk_serial(chunk)
            _repair_and_tally(chunk)
            _checkpoint(
                db,
                job,
                claim,
                stream="gen_outline_directions",
                draft_directions=[_direction_draft_dict(d) for d in drafts],
                phase="batch",
                count=count,
                structured_count=structured_n,
            )
    else:
        # 主线程装配 prompt；线程池仅并行 HTTP；落库/校验回主线程
        prepared: list[tuple[list[_DraftDirection], list[tuple[str, str]], object, RenderedPrompt]] = []
        for chunk in pending_chunks:
            chapter_pairs = [((d.chapter_key or d.id), d.title) for d in chunk]
            inputs, rendered = _prepare_directions_batch_render(
                db,
                project_id,
                chapters=chapter_pairs,
                plan_text=plan_text,
                prompt_version=snapshot.version,
                biz_type=biz_type,
                biz_subtype=biz_subtype,
                biz_detail=biz_detail,
            )
            prepared.append((chunk, chapter_pairs, inputs, rendered))

        logger.info(
            "directions parallel batches=%s workers=%s project=%s",
            len(prepared),
            parallelism,
            project_id,
        )
        abort_fn = _make_job_id_abort(job.id)
        pool = ThreadPoolExecutor(max_workers=parallelism)
        try:
            futures = {
                pool.submit(
                    _invoke_directions_llm,
                    rendered=rendered,
                    resolved=resolved,
                    should_abort=abort_fn,
                ): idx
                for idx, (_c, _p, _i, rendered) in enumerate(prepared)
            }
            for fut in as_completed(futures):
                _raise_if_cancelled(db, job)
                idx = futures[fut]
                chunk, _pairs, inputs, rendered = prepared[idx]
                try:
                    llm_out = fut.result()
                    raw_items = _finalize_directions_llm_result(
                        db=db,
                        job=job,
                        user_id=user_id,
                        project_id=project_id,
                        resolved=resolved,
                        operation="gen_outline_directions_batch",
                        rendered=rendered,
                        inputs=inputs,
                        llm_out=llm_out,
                        raw=llm_out.content,
                    )
                    _apply_directions_llm(chunk, raw_items)
                except LlmCancelled as exc:
                    raise OutlineJobError("用户取消", retryable=True) from exc
                except OutlineJobError as exc:
                    if "用户取消" in (exc.message or ""):
                        raise
                    logger.warning(
                        "directions batch failed, fallback serial project=%s titles=%s",
                        project_id,
                        [d.title for d in chunk],
                    )
                    _fallback_chunk_serial(chunk)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "directions parallel invoke failed project=%s titles=%s err=%s",
                        project_id,
                        [d.title for d in chunk],
                        exc,
                    )
                    _fallback_chunk_serial(chunk)
                _repair_and_tally(chunk)
                _checkpoint(
                    db,
                    job,
                    claim,
                    stream="gen_outline_directions",
                    draft_directions=[_direction_draft_dict(d) for d in drafts],
                    phase="batch",
                    count=count,
                    structured_count=structured_n,
                    parallel=True,
                )
        finally:
            # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
            pool.shutdown(wait=True, cancel_futures=True)

    draft_dicts = [_direction_draft_dict(d) for d in drafts]
    result: dict = {
        "project_id": project_id,
        "count": count,
        "structured_count": structured_n,
        "model_ref": resolved.model_ref,
        "prompt_key": snapshot.key,
        "prompt_version": snapshot.version,
        "draft_directions": draft_dicts,
        **({"resolved_at_execution": True} if snapshot.resolved_at_execution else {}),
    }

    if not publish:
        _checkpoint(db, job, claim, draft_directions=draft_dicts, phase="directions_ready")
        return result

    _raise_if_cancelled(db, job)
    try:
        require_publish(db, job, claim)
        with db.begin_nested():
            repo.replace_directions(project_id, _directions_from_drafts(project_id, drafts))
        db.commit()
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except Exception:
        db.rollback()
        raise
    result["formal_published"] = True
    return result


def handle_gen_outline(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    *,
    publish: bool = True,
    prompt_snapshot_override: dict | None = None,
    draft_directions: list[dict] | None = None,
) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if not user_id:
        raise OutlineJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    effective = _effective_payload(payload, prompt_snapshot_override)
    try:
        snapshot = resolve_job_prompt_snapshot(effective, "outline.generate")
    except PromptVersionUnavailableError as exc:
        raise OutlineJobError(exc.message) from exc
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
    repo = OutlineRepository(db)
    # 流水线传入草稿方向；独立 Job 读正式表
    if draft_directions is not None:
        dir_rows_for_batch = [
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
        dir_rows_for_batch = [
            _DraftDirection(
                id=d.id,
                sort=d.sort,
                title=d.title,
                content_md=d.content_md or "",
                chapter_key=d.chapter_key,
            )
            for d in formal_dirs
        ]
    dir_triples = [
        (
            (getattr(d, "chapter_key", None) or "").strip(),
            d.title,
            d.content_md or "",
        )
        for d in dir_rows_for_batch
        if (d.title or "").strip()
    ]
    expected_l1 = _direction_key_title_pairs(dir_rows_for_batch)
    directions_block: str | None = None
    if dir_triples:
        directions_block = format_directions_block(dir_triples)
    outline_inputs = build_outline_prompt_inputs(
        db,
        project_id,
        plan_text=plan_text,
        directions_block=directions_block,
        catalog_chapters=catalog_chapters,
        direction_chapters=dir_triples or None,
    )
    biz_type, biz_subtype, biz_detail = _biz_from_snapshot(snapshot, outline_inputs.biz)
    # 多章一律分批：每批小而稳，降低 finish_length；单章仍走整树
    top_chapters = catalog_chapters or outline_inputs.catalog_lines or []
    use_batches = len(top_chapters) > 1
    # 批预算分母与权重均按 top_chapters，避免与 chapter_count 漂移错位
    n_top = len(top_chapters)
    lo, hi = node_count_budget(n_top if n_top > 0 else outline_inputs.chapter_count)
    batch_weights = [
        2 if is_priority_direction_chapter(str(ch)) else 1 for ch in top_chapters
    ]
    batch_budgets = (
        allocate_batch_node_budgets(n_top, batch_weights) if use_batches else []
    )

    def _truncate_ctx(text: str, limit: int) -> str:
        body = text or ""
        if len(body) <= limit:
            return body
        return body[:limit] + "…"

    def _render_for_scope(
        scope: str,
        chapter_slice: list[str] | None = None,
        *,
        node_count_min: int | None = None,
        node_count_max: int | None = None,
        directions_override: str | None = None,
        plan_excerpt_override: str | None = None,
        score_catalog_override: str | None = None,
        hard_facts_override: str | None = None,
    ) -> RenderedPrompt:
        basis_text = outline_inputs.catalog_basis
        if chapter_slice:
            basis_text = "目录依据（本批）：\n" + "\n".join(f"- {c}" for c in chapter_slice)
        n = len(chapter_slice) if chapter_slice else outline_inputs.chapter_count
        return render_outline_generate(
            catalog_basis=basis_text,
            directions=(
                directions_override
                if directions_override is not None
                else outline_inputs.directions
            ),
            plan_excerpt=(
                plan_excerpt_override
                if plan_excerpt_override is not None
                else outline_inputs.plan_excerpt
            ),
            score_catalog=(
                score_catalog_override
                if score_catalog_override is not None
                else outline_inputs.score_catalog
            ),
            hard_facts=(
                hard_facts_override
                if hard_facts_override is not None
                else outline_inputs.hard_facts
            ),
            basis_mode=outline_inputs.basis_mode if (outline_inputs.basis_mode == "score" or catalog) else "score",
            catalog_style=catalog_style or "通用",
            target_depth=catalog_level if catalog_level is not None else 4,
            chapter_count=max(1, n),
            node_count_min=node_count_min,
            node_count_max=node_count_max,
            scope_mode=scope,
            biz_type=biz_type,
            biz_subtype=biz_subtype,
            biz_detail=biz_detail,
            version=snapshot.version,
        )

    rendered = _render_for_scope("整树")
    if outline_inputs.context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    chat_messages = list(rendered.messages)

    last_node_n = 0
    last_commit_at = 0.0

    def _on_outline_delta(accumulated: str) -> None:
        """流式只推进度与 draft_nodes 检查点；正式目录仅在成功 + fencing 后 replace_all。"""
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
        _checkpoint(
            db,
            job,
            claim,
            stream="outline_tree",
            node_count=last_node_n,
            preview_titles=titles,
            draft_nodes=[_node_to_draft(n) for n in nodes],
        )

    llm_out = None
    try:
        if use_batches:
            # 分批：每批一级章生成子树，再合并；节点预算按全树比例切分
            # Job 重试：回填已覆盖一级章的子树，避免整树重跑
            prior_draft_nodes = _read_job_result_dict(job).get("draft_nodes")
            prior_merged = _draft_nodes_as_merged_raw(
                prior_draft_nodes if isinstance(prior_draft_nodes, list) else []
            )
            covered = _l1_titles_from_merged_raw(prior_merged)
            top_set = {str(c).strip() for c in top_chapters if str(c).strip()}
            seed_titles = covered & top_set
            merged_raw: list[dict] = _filter_merged_raw_for_l1_titles(prior_merged, seed_titles)
            total_prompt = 0
            total_completion = 0
            total_reasoning = 0
            last_finish = None
            batch_rendered = rendered
            if seed_titles:
                logger.info(
                    "outline batch resume skip chapters=%s project=%s",
                    sorted(seed_titles),
                    project_id,
                )

            def _merge_batch_llm_out(
                *,
                idx: int,
                ch: str,
                b_hi: int,
                batch_out: LlmResult,
                batch_rendered_local: RenderedPrompt,
            ) -> None:
                """主线程：校验 / 按一级章原序合并 / 检查点。"""
                nonlocal total_prompt, total_completion, total_reasoning, last_finish
                nonlocal batch_rendered, llm_out
                llm_out = batch_out
                batch_rendered = batch_rendered_local
                try:
                    reject_if_finish_length(batch_out, kind="目录")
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
                        error_code="finish_length",
                        prompt_tokens=batch_out.usage.prompt_tokens,
                        completion_tokens=batch_out.usage.completion_tokens,
                        total_tokens=batch_out.usage.total_tokens,
                        reasoning_tokens=batch_out.usage.reasoning_tokens,
                        prompt_key=batch_rendered_local.key,
                        prompt_version=batch_rendered_local.version,
                        rendered_prompt_hash=batch_rendered_local.prompt_hash,
                        input_chars=batch_rendered_local.input_chars,
                        output_chars=len(batch_out.content or ""),
                        requested_max_tokens=batch_rendered_local.max_tokens,
                        finish_reason=batch_out.finish_reason,
                        context_truncated=batch_rendered_local.context_truncated,
                    )
                    raise OutlineJobError(exc.message, retryable=False) from exc
                total_prompt += batch_out.usage.prompt_tokens or 0
                total_completion += batch_out.usage.completion_tokens or 0
                total_reasoning += batch_out.usage.reasoning_tokens or 0
                last_finish = batch_out.finish_reason
                dto = extract_and_validate_object(
                    batch_out.content or "", model=OutlineLlmOutput, kind="目录"
                )
                dto.assert_score_refs_allowlist(outline_inputs.score_allowlist)
                batch_expected = [
                    (
                        (getattr(d, "chapter_key", None) or "").strip(),
                        (d.title or "").strip(),
                    )
                    for d in dir_rows_for_batch
                    if (d.title or "").strip() == str(ch).strip()
                    and (getattr(d, "chapter_key", None) or "").strip()
                ]
                if batch_expected:
                    try:
                        # 模型常把整树多章一次吐出；先裁到本批一级章再校验
                        dto = dto.keep_expected_l1_subtrees(batch_expected)
                        dto.assert_l1_chapter_keys(batch_expected)
                    except ValueError as exc:
                        raise OutlineJobError(str(exc), retryable=True) from exc
                # 单批超预算：裁深叶子，避免合并后全局爆表并触发无意义重试
                if len(dto.nodes) > b_hi:
                    dto = dto.trim_to_max_nodes(b_hi)
                # 批次内 key 加前缀防冲突
                prefix = str(ch)[:12]
                for n in dto.nodes:
                    merged_raw.append(
                        {
                            "node_key": f"{prefix}:{n.node_key}",
                            "parent_key": (
                                f"{prefix}:{n.parent_key}" if n.parent_key else None
                            ),
                            "title": n.title,
                            "level": n.level,
                            "chapter_key": n.chapter_key,
                            "score_refs": list(n.score_refs),
                        }
                    )
                # 分批路径也写 draft，避免右侧一直「等待目录预览」
                try:
                    partial_dto = OutlineLlmOutput.model_validate({"nodes": merged_raw})
                    partial_nodes = nodes_from_outline_dto(
                        project_id, partial_dto, repo.dumps_score_refs
                    )
                    _checkpoint(
                        db,
                        job,
                        claim,
                        stream="outline_tree",
                        node_count=len(partial_nodes),
                        draft_nodes=[_node_to_draft(n) for n in partial_nodes],
                        phase="outline_batch",
                        batch_index=idx + 1,
                        batch_total=len(top_chapters),
                    )
                except Exception:  # noqa: BLE001 — 预览检查点失败不阻断正式合并
                    logger.exception(
                        "outline batch checkpoint failed job=%s batch=%s",
                        job.id,
                        idx + 1,
                    )

            def _assemble_batch_item(idx: int, ch: object) -> dict:
                """主线程装配单章分批 prompt（不发起 HTTP）。"""
                b_lo, b_hi = batch_budgets[idx]
                matched_dirs = [
                    (
                        (getattr(d, "chapter_key", None) or "").strip(),
                        d.title,
                        d.content_md or "",
                    )
                    for d in dir_rows_for_batch
                    if (d.title or "").strip() == str(ch).strip()
                ]
                batch_directions = (
                    format_directions_block(matched_dirs) if matched_dirs else ""
                )
                matched_key = matched_dirs[0][0] if matched_dirs else ""
                matched_md = matched_dirs[0][2] if matched_dirs else ""
                # 分批注入章级上下文包，避免共用 plan[:2000]
                batch_inputs = build_outline_prompt_inputs(
                    db,
                    project_id,
                    plan_text=plan_text,
                    directions_block=batch_directions or None,
                    catalog_chapters=catalog_chapters,
                    chapter_title=str(ch),
                    chapter_key=matched_key or None,
                    l1_direction_md=matched_md,
                )
                rendered_batch = _render_for_scope(
                    f"仅本章一级「{ch}」：只输出 1 个 level=1 节点及其子树，禁止输出其他一级章",
                    [ch],
                    node_count_min=b_lo,
                    node_count_max=b_hi,
                    directions_override=batch_directions,
                    plan_excerpt_override=_truncate_ctx(batch_inputs.plan_excerpt, 1200),
                    score_catalog_override=_truncate_ctx(
                        batch_inputs.score_catalog or outline_inputs.score_catalog, 2000
                    ),
                    hard_facts_override=_truncate_ctx(batch_inputs.hard_facts, 1500),
                )
                return {
                    "idx": idx,
                    "ch": ch,
                    "b_hi": b_hi,
                    "rendered": rendered_batch,
                }

            # 并行装配：跳过 resume 已覆盖章，其余主线程组 prompt
            prepared: list[dict] = []
            for idx, ch in enumerate(top_chapters):
                ch_title = str(ch).strip()
                if ch_title and ch_title in seed_titles:
                    continue
                prepared.append(_assemble_batch_item(idx, ch))

            parallelism = _llm_job_parallelism()
            use_parallel = parallelism > 1 and len(prepared) > 1

            if use_parallel:
                logger.info(
                    "outline batch parallel chapters=%s workers=%s project=%s",
                    len(prepared),
                    parallelism,
                    project_id,
                )
                abort_fn = _make_job_id_abort(job.id)
                results_by_prep: dict[int, LlmResult] = {}
                next_merge = 0
                pool = ThreadPoolExecutor(max_workers=parallelism)
                try:
                    futures = {
                        pool.submit(
                            _invoke_outline_batch_llm,
                            rendered=item["rendered"],
                            resolved=resolved,
                            should_abort=abort_fn,
                        ): prep_i
                        for prep_i, item in enumerate(prepared)
                    }
                    for fut in as_completed(futures):
                        _raise_if_cancelled(db, job)
                        prep_i = futures[fut]
                        try:
                            results_by_prep[prep_i] = fut.result()
                        except LlmCancelled as exc:
                            raise OutlineJobError("用户取消", retryable=True) from exc
                        # 按一级章原序有序合并（prepared 已按 top_chapters 顺序）
                        while next_merge in results_by_prep:
                            item = prepared[next_merge]
                            _merge_batch_llm_out(
                                idx=item["idx"],
                                ch=str(item["ch"]),
                                b_hi=item["b_hi"],
                                batch_out=results_by_prep[next_merge],
                                batch_rendered_local=item["rendered"],
                            )
                            next_merge += 1
                finally:
                    # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
                    pool.shutdown(wait=True, cancel_futures=True)
            else:
                for item in prepared:
                    _raise_if_cancelled(db, job)
                    batch_out = chat_structured_stream(
                        messages=list(item["rendered"].messages),
                        model=resolved.model_id,
                        base_url=resolved.base_url,
                        api_key=resolved.api_key,
                        temperature=item["rendered"].temperature,
                        max_tokens=item["rendered"].max_tokens,
                        should_abort=_make_stream_abort(db, job),
                        want_json=True,
                        disable_thinking=True,
                    )
                    _merge_batch_llm_out(
                        idx=item["idx"],
                        ch=str(item["ch"]),
                        b_hi=item["b_hi"],
                        batch_out=batch_out,
                        batch_rendered_local=item["rendered"],
                    )

            raw = json.dumps({"nodes": merged_raw}, ensure_ascii=False)
            llm_out = LlmResult(
                content=raw,
                usage=LlmUsage(
                    prompt_tokens=total_prompt,
                    completion_tokens=total_completion,
                    total_tokens=total_prompt + total_completion,
                    reasoning_tokens=total_reasoning,
                ),
                finish_reason=last_finish,
            )
            # 末批 RenderedPrompt 供计量；若全跳过则仍为进入循环前的整树 rendered
            rendered = batch_rendered
        else:
            llm_out = chat_structured_stream(
                messages=chat_messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                temperature=rendered.temperature,
                max_tokens=rendered.max_tokens,
                on_delta=_on_outline_delta,
                should_abort=_make_stream_abort(db, job),
                want_json=True,
                disable_thinking=True,
            )
            raw = llm_out.content
    except LlmCancelled as exc:
        raise OutlineJobError("用户取消", retryable=True) from exc
    except LlmError as exc:
        actor = db.get(User, user_id)
        usage = getattr(llm_out, "usage", None) if llm_out is not None else None
        is_truncated = "截断不完整" in (exc.message or "")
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
            error_code="finish_length" if is_truncated else "llm_error",
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(usage, "total_tokens", 0) or 0,
            reasoning_tokens=getattr(usage, "reasoning_tokens", 0) or 0,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
            finish_reason=getattr(llm_out, "finish_reason", None) if llm_out else None,
            context_truncated=rendered.context_truncated,
        )
        raise OutlineJobError(exc.message, retryable=not is_truncated) from exc

    actor = db.get(User, user_id)
    validation_status = "passed"
    if not use_batches:
        try:
            reject_if_finish_length(llm_out, kind="目录")
        except LlmError as exc:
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
                error_code="finish_length",
                prompt_tokens=llm_out.usage.prompt_tokens,
                completion_tokens=llm_out.usage.completion_tokens,
                total_tokens=llm_out.usage.total_tokens,
                reasoning_tokens=llm_out.usage.reasoning_tokens,
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                output_chars=len(raw or ""),
                requested_max_tokens=rendered.max_tokens,
                finish_reason=llm_out.finish_reason,
                context_truncated=rendered.context_truncated,
            )
            raise OutlineJobError(exc.message, retryable=False) from exc
    try:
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
    except OutlineJobError:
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
            error_code="validation",
            prompt_tokens=getattr(getattr(llm_out, "usage", None), "prompt_tokens", 0) or 0,
            completion_tokens=getattr(getattr(llm_out, "usage", None), "completion_tokens", 0) or 0,
            total_tokens=getattr(getattr(llm_out, "usage", None), "total_tokens", 0) or 0,
            reasoning_tokens=getattr(getattr(llm_out, "usage", None), "reasoning_tokens", 0) or 0,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            finish_reason=getattr(llm_out, "finish_reason", None),
            validation_status="failed",
        )
        raise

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
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        duration_ms=getattr(llm_out, "duration_ms", None),
        ttft_ms=getattr(llm_out, "ttft_ms", None),
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(raw or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        retries=getattr(llm_out, "retries", None),
        validation_status=validation_status,
        industry_profile=rendered.industry_profile_version,
    )

    # 非 score 模式：一级标题必须覆盖目录依据章（硬门禁，落库前）
    try:
        assert_basis_chapter_coverage(
            nodes,
            basis_mode=basis_mode,
            catalog_chapters=catalog_chapters or catalog,
        )
    except ValueError as exc:
        raise OutlineJobError(str(exc)) from exc

    # L1 必须携带服务端 chapter_key，禁止标题/顺序猜绑（无方向时跳过）
    if expected_l1:
        _apply_l1_chapter_keys_from_allowlist(nodes, expected_l1)

    draft_node_dicts = [_node_to_draft(n) for n in nodes]
    _checkpoint(
        db,
        job,
        claim,
        stream="outline_tree",
        draft_nodes=draft_node_dicts,
        node_count=len(nodes),
        phase="tree_ready",
    )

    result: dict = {
        "project_id": project_id,
        "node_count": len(nodes),
        "model_ref": resolved.model_ref,
        "basis_mode": basis_mode,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        "draft_nodes": draft_node_dicts,
    }
    if snapshot.resolved_at_execution:
        result["resolved_at_execution"] = True

    if not publish:
        return result

    # 正式发布前：取消与租约 CAS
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

    from app.domains.outline.score_coverage import compute_score_coverage

    coverage = compute_score_coverage(db, project_id)
    result.update(coverage.to_dict())
    result["formal_published"] = True
    return result


def handle_alloc_word_length(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    """智能篇幅：draft → CAS → 单事务落盘；已 alloc_committed 则只收口。"""
    from app.domains.jobs.fencing import job_already_formally_published, read_job_result_dict

    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if job_already_formally_published(job, phase="alloc_committed"):
        existing = read_job_result_dict(job)
        return {
            **{k: v for k, v in existing.items() if k != "partial"},
            "formal_published": True,
            "publish_phase": "alloc_committed",
            "resumed_from": "alloc_committed",
        }
    _raise_if_cancelled(db, job)
    try:
        out = OutlineService(db).apply_smart_word_length_and_advance(
            project_id,
            user_id=user_id,
            job_id=job.id,
            claim=claim,
        )
        out["formal_published"] = True
        return out
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except OutlineNotFoundError as exc:
        raise OutlineJobError(exc.message) from exc
    except OutlineGenerateError as exc:
        raise OutlineJobError(exc.message) from exc


def handle_gen_outline_pipeline(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    """Step3 流水线：方向草稿 → 目录草稿 → 单事务发布；不改写 job.payload_json。"""
    payload = json.loads(job.payload_json or "{}")
    include_alloc = bool(payload.get("include_alloc"))
    payload_frozen = dict(payload)

    def _stage(name: str, **extra: object) -> None:
        _checkpoint(
            db, job, claim, pipeline_stage=name, stream="outline_pipeline", **extra
        )

    # 已正式发布树：跳过 LLM，仅补 alloc 或直接成功
    existing = _read_job_result_dict(job)
    if existing.get("publish_phase") in ("tree_committed", "alloc_committed"):
        result = {
            **{k: v for k, v in existing.items() if k != "partial"},
            "pipeline": True,
            "formal_published": True,
            "resumed_from": existing.get("publish_phase"),
        }
        if (
            existing.get("publish_phase") == "tree_committed"
            and include_alloc
            and "alloc" not in existing
        ):
            _stage("alloc")
            alloc_result = handle_alloc_word_length(db, job, claim)
            result["alloc"] = alloc_result
            result["pipeline_stage"] = "alloc"
            result["publish_phase"] = "alloc_committed"
            try:
                require_publish(db, job, claim)
                from app.domains.jobs.progress import merge_terminal_result

                db.refresh(job)
                job.result_json = json.dumps(
                    merge_terminal_result(
                        job,
                        {
                            "alloc": alloc_result,
                            "pipeline_stage": "alloc",
                            "publish_phase": "alloc_committed",
                            "formal_published": True,
                            "partial": False,
                        },
                    ),
                    ensure_ascii=False,
                )
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
        return result

    prior_dirs = existing.get("draft_directions")
    prior_dir_list = prior_dirs if isinstance(prior_dirs, list) else []
    # Job 重试：方向已齐则跳过方向 LLM，避免「目录还在、方向又重头生成」
    if _draft_directions_all_structured(prior_dir_list) and (
        existing.get("pipeline_stage") == "tree"
        or existing.get("phase") == "directions_ready"
    ):
        draft_dirs = prior_dir_list
        directions_result = {
            "project_id": job.project_id,
            "count": len(draft_dirs),
            "structured_count": len(draft_dirs),
            "draft_directions": draft_dirs,
            "resumed_from": "draft_directions",
        }
        logger.info(
            "pipeline skip directions resume project=%s count=%s",
            job.project_id,
            len(draft_dirs),
        )
    else:
        # 重跑方向时清掉旧 draft_nodes，避免右侧仍展示上次未完成/已完成树预览
        _stage("directions", draft_nodes=[])
        dirs_snap = payload_frozen.get("directions_prompt_snapshot")
        directions_result = handle_gen_outline_directions(
            db,
            job,
            claim,
            publish=False,
            prompt_snapshot_override=dirs_snap if isinstance(dirs_snap, dict) else None,
        )
        draft_dirs = directions_result.get("draft_directions") or []
    _raise_if_cancelled(db, job)

    tree_snap = payload_frozen.get("prompt_snapshot")
    prior_tree = existing.get("draft_nodes")
    prior_tree_list = prior_tree if isinstance(prior_tree, list) else []
    catalog_titles = payload_frozen.get("chapter_titles")
    catalog_for_cover = (
        [str(x).strip() for x in catalog_titles if str(x).strip()]
        if isinstance(catalog_titles, list)
        else []
    )
    # 目录草稿已齐（含 Job 重试停在 tree_ready）：跳过树 LLM
    if (
        existing.get("phase") == "tree_ready"
        or (
            existing.get("pipeline_stage") == "tree"
            and catalog_for_cover
            and _outline_drafts_cover_chapters(prior_tree_list, catalog_for_cover)
        )
    ) and prior_tree_list:
        outline_result = {
            "project_id": job.project_id,
            "node_count": len(prior_tree_list),
            "draft_nodes": prior_tree_list,
            "resumed_from": "draft_nodes",
        }
        logger.info(
            "pipeline skip outline tree resume project=%s nodes=%s",
            job.project_id,
            len(prior_tree_list),
        )
    else:
        _stage("tree")
        outline_result = handle_gen_outline(
            db,
            job,
            claim,
            publish=False,
            prompt_snapshot_override=tree_snap if isinstance(tree_snap, dict) else None,
            draft_directions=draft_dirs if isinstance(draft_dirs, list) else None,
        )
    _raise_if_cancelled(db, job)

    project_id = job.project_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    repo = OutlineRepository(db)
    dir_objs = _drafts_from_dicts(draft_dirs if isinstance(draft_dirs, list) else [])
    node_drafts = outline_result.get("draft_nodes") or []
    nodes = _nodes_from_drafts(project_id, node_drafts if isinstance(node_drafts, list) else [])
    if not dir_objs:
        raise OutlineJobError("流水线缺少编写方向草稿")
    if not nodes:
        raise OutlineJobError("流水线缺少目录草稿")

    try:
        require_publish(db, job, claim)
        # coverage 在 commit 后尽力写入；publish_phase 必须与正式树同事务
        phase_payload = {
            "pipeline": True,
            "pipeline_stage": "tree",
            "directions": {
                k: v for k, v in directions_result.items() if k != "draft_directions"
            },
            "outline": {k: v for k, v in outline_result.items() if k != "draft_nodes"},
            "project_id": project_id,
            "node_count": outline_result.get("node_count"),
            "formal_published": True,
            "publish_phase": "tree_committed",
            "partial": False,
        }
        with db.begin_nested():
            repo.replace_directions(project_id, _directions_from_drafts(project_id, dir_objs))
            repo.replace_all(project_id, nodes)
            # 与正式稿同事务写入恢复标记（禁止仅靠事后 progress）
            from app.domains.jobs.progress import merge_terminal_result

            db.refresh(job)
            merged_phase = merge_terminal_result(job, phase_payload)
            job.result_json = json.dumps(merged_phase, ensure_ascii=False)
        db.commit()
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except Exception:
        db.rollback()
        raise

    from app.domains.outline.score_coverage import compute_score_coverage

    try:
        coverage = compute_score_coverage(db, project_id)
        cov = coverage.to_dict()
    except Exception:  # noqa: BLE001 — coverage 失败不回滚已发布正式稿
        cov = {}
    outline_public = {
        k: v
        for k, v in outline_result.items()
        if k != "draft_nodes"
    }
    outline_public.update(cov)
    result: dict = {
        "pipeline": True,
        "pipeline_stage": "tree",
        "directions": {k: v for k, v in directions_result.items() if k != "draft_directions"},
        "outline": outline_public,
        "project_id": project_id,
        "node_count": outline_result.get("node_count"),
        **cov,
        "coverage_report": {
            "score_coverage": cov.get("score_coverage"),
            "scheme_coverage": cov.get("scheme_coverage"),
            "leaf_inherited_coverage": cov.get("leaf_inherited_coverage"),
            "leaf_direct_mapped": cov.get("leaf_direct_mapped"),
            "leaf_inherited_mapped": cov.get("leaf_inherited_mapped"),
            "unmapped_score_ids": cov.get("unmapped_score_ids"),
            "leaf_unmapped_ids": cov.get("leaf_unmapped_ids"),
            "hint": (
                "技术评分项映射或叶章节评分依据偏低，请人工核对"
                if (
                    float(cov.get("scheme_coverage") or 1) < 0.7
                    or float(
                        cov.get("leaf_with_refs_ratio")
                        or cov.get("leaf_inherited_coverage")
                        or 1
                    )
                    < 0.7
                )
                else None
            ),
        },
        "formal_published": True,
        "publish_phase": "tree_committed",
    }
    # 尽力刷新快照（含 coverage）；失败不影响已持久化的 tree_committed
    try:
        _checkpoint(
            db,
            job,
            claim,
            **{k: v for k, v in result.items() if k not in ("partial",)},
        )
    except Exception:  # noqa: BLE001
        pass

    if include_alloc:
        _stage("alloc")
        alloc_result = handle_alloc_word_length(db, job, claim)
        result["alloc"] = alloc_result
        result["pipeline_stage"] = "alloc"
        result["publish_phase"] = "alloc_committed"
        try:
            require_publish(db, job, claim)
            from app.domains.jobs.progress import merge_terminal_result

            db.refresh(job)
            job.result_json = json.dumps(
                merge_terminal_result(job, {
                    "alloc": alloc_result,
                    "pipeline_stage": "alloc",
                    "publish_phase": "alloc_committed",
                    "formal_published": True,
                    "partial": False,
                }),
                ensure_ascii=False,
            )
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    return result
