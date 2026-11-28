"""章节 Job 处理器。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter, ChapterKnowledgeEvidence
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.progress import publish_job_progress
from app.domains.knowledge.matching import (
    RETRIEVER_VERSION,
    KnowledgeFragment,
    KnowledgeMatchResult,
    match_knowledge_excerpts,
)
from app.domains.outline.chapter_titles import score_item_for_tech_body
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import resolve_scores_by_refs
from app.domains.plan.chapter_context import (
    ChapterQuery,
    assemble_chapter_context,
    format_chapter_context_compact,
    role_from_project_biz,
)
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import ChatMessage, LlmCancelled, LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user, ResolvedLlm
from app.integrations.llm import openai_compat
from app.integrations.llm.cost_estimate import estimate_cost_cny, tokens_per_sec
from app.integrations.llm.prompts import resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError, RenderedPrompt
from app.integrations.llm.prompts.chapter import (
    assert_single_request_target,
    chapter_max_tokens_for_chars,
    format_contract_from_write_meta,
    render_chapter_rewrite,
    render_chapter_write,
    resolve_table_policy,
    rewrite_char_bounds_from_prior,
    target_char_bounds,
)
from app.domains.outline.score_coverage import compute_score_coverage
from app.domains.chapters.validators import (
    collect_fact_allowlist,
    count_content_chars,
    is_repairable_only,
    validate_chapter_markdown,
    validate_chapter_rewrite,
)

logger = logging.getLogger(__name__)

PLAN_SLICE_LIMIT = 1200
PARSE_SNIPPET_LIMIT = 3000
SCORE_SECTION_LIMIT = 2500
KNOWLEDGE_CONTEXT_LIMIT = 2400
REWRITE_PRIOR_LIMIT = 6000
# 工程上下文 + 一级方向合入 plan 围栏前的总预算
ENG_PLAN_PREFIX_LIMIT = 4200
# 流式撰写：正文增量落库阈值（字数或时间）— 优先可见进度
STREAM_COMMIT_MIN_CHARS = 120
STREAM_COMMIT_MIN_SEC = 0.35


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _resolve_appellation(project, biz_role: str | None) -> str:
    raw = (getattr(project, "appellation", None) or "").strip() if project else ""
    if raw:
        return raw[:64]
    if biz_role == "监理":
        return "监理机构"
    if biz_role in ("检测", "养护"):
        return "我方"
    if biz_role == "施工":
        return "项目部"
    return "我方"

_PARAGRAPH_MODE_LABELS = {
    "plain": "普通段落",
    "titled": "小标题分段",
    "composite": "复合结构",
}
_WRITING_STYLE_LABELS = {
    "general": "通用表述",
    "data": "数据论证",
    "concise": "简洁精炼",
    "practical": "实务落地",
}
_LEADING_NUM_RE = re.compile(
    r"^[\d一二三四五六七八九十百千]+[\.、．\s]+",
)
_ATX_HEADING_LINE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")

USER_CANCEL_MESSAGE = "用户取消"


class ChapterJobError(Exception):
    """章节 Job 业务失败。retryable=False 表示确定性错误，勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _is_cancel_message(message: str) -> bool:
    return USER_CANCEL_MESSAGE in (message or "") or "用户取消" in (message or "")


def _load_plan_md(db: Session, project_id: str) -> str:
    row = db.get(WritingPlan, project_id)
    if row is None or not row.content_md:
        return "（暂无写作规划，请结合目录标题与招文自行展开。）"
    return row.content_md.strip()


def _plan_excerpt(db: Session, project_id: str) -> str:
    """兼容入口：返回规划全文（截断由 _slice_plan_for_chapter 负责）。"""
    return _load_plan_md(db, project_id)


def _node_path_titles(node: OutlineNode, nodes_map: dict[str, OutlineNode]) -> str:
    parts: list[str] = []
    cur: OutlineNode | None = node
    guard = 0
    while cur is not None and guard < 16:
        parts.append(cur.title)
        cur = nodes_map.get(cur.parent_id) if cur.parent_id else None
        guard += 1
    parts.reverse()
    return " / ".join(parts)


def _effective_score_refs(
    node: OutlineNode,
    nodes_map: dict[str, OutlineNode],
) -> list[str]:
    """叶子自身 score_refs 优先；有则只用叶子，无则取最近祖先（不整链合并）。"""
    own = OutlineRepository.loads_score_refs(node.score_refs_json) or []
    own_out = [str(r).strip() for r in own if str(r).strip()]
    if own_out:
        return own_out
    cur: OutlineNode | None = nodes_map.get(node.parent_id) if node.parent_id else None
    guard = 0
    while cur is not None and guard < 16:
        refs = OutlineRepository.loads_score_refs(cur.score_refs_json) or []
        out = [str(r).strip() for r in refs if str(r).strip()]
        if out:
            return out
        cur = nodes_map.get(cur.parent_id) if cur.parent_id else None
        guard += 1
    return []


def _l1_outline_node(
    node: OutlineNode,
    nodes_map: dict[str, OutlineNode],
) -> OutlineNode | None:
    """沿 parent_id 找到一级章（无父或 level<=1）。"""
    cur: OutlineNode | None = node
    guard = 0
    while cur is not None and guard < 16:
        parent_id = cur.parent_id
        if not parent_id:
            return cur
        if int(getattr(cur, "level", 0) or 0) <= 1:
            return cur
        parent = nodes_map.get(parent_id)
        if parent is None:
            return cur
        cur = parent
        guard += 1
    return cur


def _load_l1_direction_content(
    db: Session,
    project_id: str,
    l1_title: str,
    *,
    chapter_key: str | None = None,
) -> str:
    """按 L1 chapter_key 匹配 OutlineDirection；无 key 时才标题兜底。"""
    rows = OutlineRepository(db).list_directions(project_id)
    key = (chapter_key or "").strip()
    if key:
        for row in rows:
            if (getattr(row, "chapter_key", None) or "").strip() == key:
                return (row.content_md or "").strip()
    title = (l1_title or "").strip()
    if not title:
        return ""
    # 精确匹配优先，再宽松包含（仅旧数据无 key）
    for row in rows:
        if (row.title or "").strip() == title:
            return (row.content_md or "").strip()
    for row in rows:
        rt = (row.title or "").strip()
        if rt and (rt in title or title in rt):
            return (row.content_md or "").strip()
    return ""


def _slice_plan_for_chapter(plan_md: str, title: str, path: str) -> str:
    """截取与本章标题/路径末段相关的规划段落；无命中返回空（不回退文首）。"""
    text = (plan_md or "").strip()
    if not text:
        return text
    last_seg = path.rsplit(" / ", 1)[-1].strip() if path else ""
    needles = [n for n in (title.strip(), last_seg) if n]
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        heading_text = stripped.lstrip("#").strip()
        if any(n in heading_text for n in needles):
            chunk = "\n".join(lines[i:])
            if len(chunk) > PLAN_SLICE_LIMIT:
                return chunk[:PLAN_SLICE_LIMIT] + "\n…（规划已截断）"
            return chunk
    return ""


def _chapter_quality_flags(
    content: str,
    title: str,
    target_words: int,
    *,
    write_meta: dict | None = None,
    finish_reason: str | None = None,
    prior_content: str | None = None,
    rewrite: bool = False,
    fact_allowlist: set[str] | None = None,
    repair_count: int = 0,
    score_coverage: float | None = None,
) -> dict:
    """结构化质量结果（§7）；failed 时由调用方拒绝发布。"""
    meta = write_meta if isinstance(write_meta, dict) else {}
    min_c, max_c, hard_c = target_char_bounds(target_words)
    if rewrite and target_words <= 0 and prior_content:
        min_c, max_c, hard_c = rewrite_char_bounds_from_prior(
            count_content_chars(prior_content)
        )
    kwargs = dict(
        title=title,
        target_words=target_words,
        min_chars=min_c,
        max_chars=max_c,
        hard_max_chars=hard_c,
        allow_table=resolve_table_policy(meta)[1],
        allow_chart=bool(meta.get("chart")),
        allow_image=bool(meta.get("image")),
        finish_reason=finish_reason,
        fact_allowlist=fact_allowlist,
        repair_count=repair_count,
        score_coverage=score_coverage,
    )
    if rewrite:
        result = validate_chapter_rewrite(
            content, prior_content=prior_content or "", **kwargs
        )
    else:
        result = validate_chapter_markdown(content, **kwargs)
    return result.to_dict()


def _attempt_markdown_repair(
    *,
    resolved: ResolvedLlm,
    content: str,
    flags: list[str],
    node_title: str,
    max_tokens: int,
    target_words: int = 0,
    hard_max_chars: int = 0,
) -> LlmResult:
    """对可修复标志做一次定向 Markdown 修复（不走完整 rewrite 注册表）。

    超硬上限时走压缩指令，避免同 prompt 整章重写仍超限。
    返回完整 LlmResult，由调用方记用量。
    """
    flag_set = set(flags or [])
    flag_text = "、".join(flags) if flags else "格式问题"
    compress_hint = ""
    repair_max = min(max_tokens, 4800)
    if flag_set & {"overshoot_gt_120", "overshoot_gt_110"}:
        limit = int(hard_max_chars or 0)
        if limit <= 0 and target_words > 0:
            _lo, _hi, limit = target_char_bounds(target_words)
        if limit > 0:
            compress_hint = (
                f"\n篇幅要求：压缩到不超过 {limit} 个汉字（去空白计字），"
                "优先删套话与重复展开，保留硬事实、评分响应与可核验动作；"
                "不得换题或整章重写。"
            )
            # 压缩输出远短于原写：收紧 token，约为整章写的 1/3 量级
            repair_max = min(repair_max, max(800, int(limit * 1.2) + 256))
    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标正文 Markdown 校对助手。仅修复用户指出的问题，"
                "不得新增招文未给出的标准号、金额、日期或百分比；"
                "不得改写无关段落；输出完整修订后的本章 Markdown 正文。"
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"章节标题：{node_title}\n"
                f"待修复标志：{flag_text}"
                f"{compress_hint}\n\n"
                f"原文：\n{content}"
            ),
        ),
    ]
    # 按 token 预算放宽超时：约 30 token/s 下限 + 缓冲，避免修复把整章打死
    timeout_sec = min(180.0, max(90.0, repair_max / 25.0 + 30.0))
    llm_out = openai_compat.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        temperature=0.1,
        max_tokens=repair_max,
        timeout_sec=timeout_sec,
    )
    if (llm_out.finish_reason or "").strip().lower() == "length":
        raise LlmError("定向修复输出被截断，正文未发布")
    return llm_out


def _record_chapter_usage(
    db: Session,
    prepared: _ChapterPrepared,
    llm_out: LlmResult,
    *,
    status: str,
    operation: str | None = None,
    error_code: str | None = None,
) -> None:
    actor = db.get(User, prepared.user_id)
    rendered = prepared.rendered
    resolved = prepared.resolved
    record_usage(
        db,
        user_id=prepared.user_id,
        username=actor.username if actor else None,
        project_id=prepared.project_id,
        job_id=prepared.job_id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation or prepared.operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status=status,
        error_code=error_code,
        duration_ms=llm_out.duration_ms,
        ttft_ms=llm_out.ttft_ms,
        est_cost_cny=estimate_cost_cny(
            model=resolved.model_id,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
        )
        if status == "succeeded"
        else None,
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        retries=llm_out.retries,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(llm_out.content or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        industry_profile=rendered.industry_profile_version,
    )


def _node_title(nodes: dict[str, OutlineNode], node_id: str) -> str:
    node = nodes.get(node_id)
    return node.title if node else "未命名章节"


def _load_write_meta(raw: str | None) -> dict | None:
    """解析节点落库的 write_meta_json（可信 JSON，非 LLM 输出）。"""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _write_meta_prompt_section(meta: dict | None) -> str:
    """把节点写作设置压成短中文约束段落。"""
    if not meta:
        return ""
    lines: list[str] = []
    direction = str(meta.get("direction") or "").strip()
    if direction:
        lines.append(f"- 写作方向：{direction}")
    require = str(meta.get("require") or "").strip()
    if require:
        lines.append(f"- 必须满足：{require}")
    paragraph_mode = str(meta.get("paragraph_mode") or "").strip()
    if paragraph_mode:
        label = _PARAGRAPH_MODE_LABELS.get(paragraph_mode, paragraph_mode)
        lines.append(f"- 段落模式：{label}")
    writing_style = str(meta.get("writing_style") or "").strip()
    if writing_style:
        label = _WRITING_STYLE_LABELS.get(writing_style, writing_style)
        lines.append(f"- 文风：{label}")
    media: list[str] = []
    if meta.get("chart"):
        media.append("图表")
    if meta.get("table"):
        media.append("表格")
    if meta.get("image"):
        media.append("配图说明")
    if media:
        lines.append(f"- 内容形态：适当加入{'、'.join(media)}")
    if not lines:
        return ""
    return "## 本章写作设置\n" + "\n".join(lines)


def _resolve_knowledge_match(
    db: Session,
    *,
    project: Project | None,
    outline_node_id: str | None,
    node_title: str,
    score_query_text: str | None,
) -> KnowledgeMatchResult:
    """按节点/项目策略匹配知识；资产主体固定为 project.user_id。"""
    from app.domains.knowledge.enums import KnowledgeRetrievalMode
    from app.domains.knowledge.policy import KnowledgePolicyService

    if project is None:
        return KnowledgeMatchResult(
            text="",
            hits=[],
            unused_reason="mode_none",
            retrieval_mode=KnowledgeRetrievalMode.NONE.value,
        )
    node = db.get(OutlineNode, outline_node_id) if outline_node_id else None
    effective = KnowledgePolicyService(db).resolve_effective_for_node(project, node)
    result = match_knowledge_excerpts(
        db,
        project.user_id,
        node_title,
        score_query_text=score_query_text,
        mode=effective.mode,
        selected_ids=effective.knowledge_ids or None,
    )
    # 证据记录有效模式（节点白名单优先于 matching 的 selected/auto）
    result.retrieval_mode = effective.retrieval_mode
    return result


@dataclass
class ChapterGenerateResult:
    content: str
    knowledge_hits: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    fragments: list[KnowledgeFragment] = field(default_factory=list)
    retrieval_mode: str = "auto"
    unused_reason: str | None = None
    retriever_version: str = RETRIEVER_VERSION


def _excerpt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _publish_knowledge_evidence(
    db: Session,
    *,
    chapter: Chapter,
    job_id: str | None,
    fragments: list[KnowledgeFragment],
    retrieval_mode: str,
    unused_reason: str | None,
    retriever_version: str = RETRIEVER_VERSION,
) -> None:
    """与正文同事务写入证据；仅在版本检查与 fencing 通过后调用。"""
    chapter.knowledge_unused_reason = unused_reason if not fragments else None
    for frag in fragments:
        db.add(
            ChapterKnowledgeEvidence(
                id=str(uuid4()),
                chapter_id=chapter.id,
                job_id=job_id,
                chapter_version=int(chapter.version or 1),
                knowledge_item_id=frag.knowledge_item_id,
                knowledge_title_snapshot=frag.knowledge_title,
                chunk_id=frag.chunk_id,
                heading_path=frag.heading_path or "",
                retrieval_mode=retrieval_mode,
                item_content_hash=frag.item_content_hash,
                excerpt_text=frag.excerpt_text,
                excerpt_hash=_excerpt_hash(frag.excerpt_text),
                prompt_order=frag.prompt_order,
                retriever_version=retriever_version,
                knowledge_revision=frag.item_content_hash,
            )
        )


def _chapter_score_prompt_section(
    db: Session,
    project_id: str,
    score_refs: list[str] | None,
) -> str:
    """按目录节点 score_refs 拼装本章须回应的评分点段落。"""
    if not score_refs:
        return ""
    row = db.get(ParseResult, project_id)
    if row is None:
        return ""
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        raw_scores = []
    matched = [
        item
        for item in resolve_scores_by_refs(raw_scores, score_refs)
        if score_item_for_tech_body(item)
    ]
    if not matched:
        return ""
    lines: list[str] = []
    for item in matched:
        pts = item.get("points")
        pts_s = f"（{pts}分）" if pts is not None and pts != "" else ""
        lines.append(f"- {item['name']}{pts_s}")
        detail = str(item.get("detail") or "").strip()
        if detail and detail != item["name"]:
            clipped = detail if len(detail) <= 500 else detail[:500] + "…"
            lines.append(f"  细则：{clipped}")
    return "## 本章须响应的评分点\n" + "\n".join(lines)


def _tech_body_score_refs(
    db: Session,
    project_id: str,
    score_refs: list[str] | None,
) -> list[str]:
    """过滤后仅保留适合技术方案正文响应的 score ref（与 prompt 段一致）。"""
    if not score_refs:
        return []
    row = db.get(ParseResult, project_id)
    if row is None:
        return list(score_refs)
    try:
        raw_scores = json.loads(row.scores_json or "[]")
    except json.JSONDecodeError:
        return list(score_refs)
    matched = resolve_scores_by_refs(raw_scores, score_refs)
    keep = {str(item.get("id") or "") for item in matched if score_item_for_tech_body(item)}
    return [r for r in score_refs if str(r).strip() in keep]


def _job_cancel_requested(db: Session, job_id: str) -> bool:
    """从 DB 刷新后检查协作取消标记（仅在叶子循环间隙生效）。"""
    row = db.get(Job, job_id)
    if row is None:
        return False
    db.refresh(row)
    return bool(row.cancel_requested)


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


def _serialize_knowledge_hits(hits: list) -> str:
    """命中条目仅落 id/title，不落摘录全文（与证据表双写兼容窗）。"""
    payload = [{"id": h.id, "title": h.title} for h in hits]
    return json.dumps(payload, ensure_ascii=False)


def _serialize_knowledge_hits_from_fragments(fragments: list[KnowledgeFragment]) -> str:
    """由证据片段推导 hits，保持条目顺序去重。"""
    seen: set[str] = set()
    payload: list[dict[str, str]] = []
    for frag in fragments:
        if frag.knowledge_item_id in seen:
            continue
        seen.add(frag.knowledge_item_id)
        payload.append({"id": frag.knowledge_item_id, "title": frag.knowledge_title})
    return json.dumps(payload, ensure_ascii=False)


def _chapter_score_names_from_body(score_body: str) -> list[str]:
    """从评分 prompt 段正文解析评分点名称（与 - name（分）行格式一致）。"""
    names: list[str] = []
    for line in (score_body or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("- "):
            continue
        name = stripped[2:].strip()
        if "（" in name and name.endswith("分）"):
            name = name[: name.rfind("（")].strip()
        if name:
            names.append(name)
    return names


def _chapter_score_coverage(content: str, score_names: list[str]) -> float | None:
    """章内软覆盖率：评分名作子串命中比例；无名称时不打分。"""
    if not score_names:
        return None
    body = content or ""
    hit = sum(1 for n in score_names if n.strip() and n.strip() in body)
    return hit / len(score_names)


@dataclass
class _ChapterPrepared:
    """主线程装配产物；线程池仅消费 rendered/resolved 做 HTTP。"""

    rendered: RenderedPrompt
    resolved: ResolvedLlm
    operation: str
    knowledge_hits: list
    knowledge_fragments: list[KnowledgeFragment]
    knowledge_retrieval_mode: str
    knowledge_unused_reason: str | None
    retriever_version: str
    fact_allowlist: set[str]
    write_meta: dict | None
    target_words: int
    prior_text: str
    rewrite: bool
    node_title: str
    chapter_id: str
    user_id: str
    project_id: str
    job_id: str | None
    score_names: list[str] = field(default_factory=list)


def _prepare_chapter_generation(
    db: Session,
    *,
    user_id: str,
    project_id: str,
    chapter: Chapter,
    node_title: str,
    model_ref_override: str | None,
    rewrite: bool,
    job_id: str | None = None,
    outline_node_id: str | None = None,
    node_path: str | None = None,
    nodes_map: dict[str, OutlineNode] | None = None,
    shared_resolved: ResolvedLlm | None = None,
    shared_parse_ctx: str | None = None,
    shared_plan_ctx: str | None = None,
    prompt_version: str | None = None,
    snapshot_biz_type: str | None = None,
    snapshot_biz_subtype: str | None = None,
    snapshot_biz_detail: str | None = None,
    use_snapshot_biz: bool = False,
    rewrite_requirements: str = "",
) -> _ChapterPrepared:
    if shared_resolved is not None:
        resolved = shared_resolved
    else:
        defaults = SettingsAiRepository(db).get_defaults(user_id)
        if rewrite and defaults:
            default_ref = (
                defaults.rewrite_model_ref or defaults.write_model_ref or defaults.plan_model_ref
            )
        elif defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        else:
            default_ref = None
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )

    parse_ctx = (
        shared_parse_ctx
        if shared_parse_ctx is not None
        else build_parse_context(db, project_id, md_limit=PARSE_SNIPPET_LIMIT, purpose="chapter")
    )
    if len(parse_ctx) > PARSE_SNIPPET_LIMIT:
        parse_ctx = parse_ctx[:PARSE_SNIPPET_LIMIT] + "\n…（招文已截断）"
    # 已确认项目事实置顶且不参与截断；同时进入 fact allowlist（见下方 collect_fact_allowlist）
    from app.domains.projects.facts_service import format_confirmed_facts_block

    facts_block = format_confirmed_facts_block(db, project_id)
    if facts_block:
        parse_ctx = "\n\n".join((facts_block, parse_ctx))
    plan_src = shared_plan_ctx if shared_plan_ctx is not None else _load_plan_md(db, project_id)
    path_for_slice = node_path or node_title

    score_refs: list[str] | None = None
    target_words = 0
    write_meta: dict | None = None
    outline_node: OutlineNode | None = None
    if outline_node_id:
        if nodes_map and outline_node_id in nodes_map:
            outline_node = nodes_map[outline_node_id]
        else:
            outline_node = db.get(OutlineNode, outline_node_id)
        if outline_node is not None:
            if nodes_map:
                score_refs = _effective_score_refs(outline_node, nodes_map)
            else:
                score_refs = OutlineRepository.loads_score_refs(outline_node.score_refs_json)
            # 资信/证明材料向细则不进正文响应与章级 score 上下文
            score_refs = _tech_body_score_refs(db, project_id, score_refs)
            target_words = int(outline_node.target_words or 0)
            write_meta = _load_write_meta(outline_node.write_meta_json)

    # 单次目标超过 3600：确定性拒绝，勿重试整 Job
    try:
        assert_single_request_target(target_words)
    except ValueError as exc:
        raise ChapterJobError(str(exc), retryable=False) from exc

    project = db.get(Project, project_id)
    biz_role = None
    if project is not None:
        biz_role = role_from_project_biz(
            getattr(project, "biz_type", None),
            getattr(project, "biz_subtype", None),
        )
    appellation = _resolve_appellation(project, biz_role)
    l1_direction = ""
    chapter_key: str | None = None
    ancestor_titles: tuple[str, ...] = ()
    if outline_node is not None and nodes_map:
        l1 = _l1_outline_node(outline_node, nodes_map)
        if l1 is not None:
            chapter_key = (getattr(l1, "chapter_key", None) or "").strip() or None
            l1_direction = _load_l1_direction_content(
                db,
                project_id,
                l1.title or "",
                chapter_key=chapter_key,
            )
        # 路径标题（不含本章）作祖先
        path_parts = [p.strip() for p in path_for_slice.split(" / ") if p.strip()]
        if path_parts and path_parts[-1] == (node_title or "").strip():
            ancestor_titles = tuple(path_parts[:-1])
        else:
            ancestor_titles = tuple(path_parts)
    ctx_pack = assemble_chapter_context(
        db,
        ChapterQuery(
            project_id=project_id,
            chapter_key=chapter_key,
            outline_node_id=outline_node_id,
            title=node_title,
            ancestor_titles=ancestor_titles,
            l1_direction_md=l1_direction,
            effective_score_refs=tuple(score_refs or ()),
            project_role=biz_role,
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        ),
        plan_text=plan_src if plan_src else "",
        nodes_map=nodes_map,
    )
    pack_plan = str(ctx_pack.get("plan_section") or "").strip()
    # pack 已匹配到规划节则用之；否则标题切片；仍无命中则空（不回退文首）
    if pack_plan:
        plan_ctx = pack_plan
    else:
        plan_ctx = _slice_plan_for_chapter(plan_src, node_title, path_for_slice)
    if len(plan_ctx) > PLAN_SLICE_LIMIT:
        plan_ctx = plan_ctx[:PLAN_SLICE_LIMIT] + "\n…（规划已截断）"

    # 【本章工程上下文】不含规划节与一级方向（方向另附，避免 compact 内重复）
    # 招文围栏已含硬事实时 eng_compact 不再重复
    include_hard = "硬指标摘录" not in (parse_ctx or "")
    eng_compact = format_chapter_context_compact(
        ctx_pack,
        include_plan_section=False,
        include_l1_direction=False,
        include_hard_facts=include_hard,
    )
    if not l1_direction:
        l1_direction = str(ctx_pack.get("l1_direction_md") or "").strip()
    eng_blocks: list[str] = []
    if eng_compact:
        eng_blocks.append(f"【本章工程上下文】\n{eng_compact}")
    if l1_direction:
        clipped = l1_direction if len(l1_direction) <= 800 else l1_direction[:800] + "…"
        eng_blocks.append(f"【一级章编写方向】\n{clipped}")
    if eng_blocks:
        eng_prefix = "\n\n".join(eng_blocks)
        if len(eng_prefix) > ENG_PLAN_PREFIX_LIMIT:
            eng_prefix = eng_prefix[:ENG_PLAN_PREFIX_LIMIT] + "\n…（工程上下文已截断）"
        plan_ctx = f"{eng_prefix}\n\n{plan_ctx}" if plan_ctx else eng_prefix

    score_section = _chapter_score_prompt_section(db, project_id, score_refs)
    score_body = score_section.replace("## 本章须响应的评分点\n", "").strip()
    if len(score_body) > SCORE_SECTION_LIMIT:
        score_body = score_body[:SCORE_SECTION_LIMIT] + "\n…（评分已截断）"
    score_names = _chapter_score_names_from_body(score_body)
    score_query_text = score_body or None
    knowledge_match = _resolve_knowledge_match(
        db,
        project=project,
        outline_node_id=outline_node_id,
        node_title=node_title,
        score_query_text=score_query_text,
    )
    knowledge_ctx = (knowledge_match.text or "").strip()
    if knowledge_ctx and len(knowledge_ctx) > KNOWLEDGE_CONTEXT_LIMIT:
        knowledge_ctx = knowledge_ctx[:KNOWLEDGE_CONTEXT_LIMIT] + "\n…（知识已截断）"
    knowledge_hits = knowledge_match.hits
    knowledge_fragments = list(knowledge_match.fragments)
    knowledge_retrieval_mode = knowledge_match.retrieval_mode or "auto"
    knowledge_unused_reason = knowledge_match.unused_reason

    format_contract = format_contract_from_write_meta(write_meta)
    # v6/v5 模板已去掉写作设置围栏；仍传参供旧版 Job 回放
    write_settings = _write_meta_prompt_section(write_meta).replace(
        "## 本章写作设置\n", ""
    ).strip() or "（无）"
    prior_content = (chapter.content_md or "") if rewrite else ""
    prior_text = ""
    if rewrite and prior_content.strip():
        prior_text = prior_content.strip()
        if len(prior_text) > REWRITE_PRIOR_LIMIT:
            prior_text = prior_text[:REWRITE_PRIOR_LIMIT] + "\n…（原文已截断）"

    min_c, max_c, hard_c = target_char_bounds(target_words)
    if rewrite and target_words <= 0:
        min_c, max_c, hard_c = rewrite_char_bounds_from_prior(
            count_content_chars(prior_text or prior_content)
        )
    # 原文或目标超过上限时：要求按小节拆分，不发超长一次请求
    if rewrite and count_content_chars(prior_text or prior_content) > 4500:
        raise ChapterJobError(
            "原文章节超过 4500 字，请按已有小节拆分后重写，勿一次整章超长请求",
            retryable=False,
        )

    biz_type = getattr(project, "biz_type", None) if project else None
    biz_subtype = getattr(project, "biz_subtype", None) if project else None
    biz_detail = getattr(project, "biz_detail", None) if project else None
    if use_snapshot_biz:
        if snapshot_biz_type is not None:
            biz_type = snapshot_biz_type
        if snapshot_biz_subtype is not None:
            biz_subtype = snapshot_biz_subtype
        if snapshot_biz_detail is not None:
            biz_detail = snapshot_biz_detail
    context_truncated = (
        "已截断" in plan_ctx
        or "已截断" in parse_ctx
        or "已截断" in score_body
        or "已截断" in knowledge_ctx
    )
    max_tokens = chapter_max_tokens_for_chars(max_c or 2400)

    # 事实 allowlist：规划+招文+评分+知识（+重写原文）
    fact_allowlist = collect_fact_allowlist(
        plan_ctx,
        parse_ctx,
        score_body,
        knowledge_ctx,
        prior_text if rewrite else "",
    )

    if rewrite:
        tender_and_scores = (
            f"{parse_ctx}\n\n{score_body}" if score_body else parse_ctx
        )
        supporting = (
            f"规划：\n{plan_ctx}\n\n知识：\n{knowledge_ctx}"
            if knowledge_ctx.strip()
            else f"规划：\n{plan_ctx}"
        )
        rendered = render_chapter_rewrite(
            chapter_path=node_path or node_title,
            chapter_title=node_title,
            write_settings=write_settings,
            tender_and_scores=tender_and_scores,
            supporting_context=supporting,
            prior_content=prior_text or "（无原文）",
            rewrite_requirements=rewrite_requirements,
            format_contract=format_contract,
            target_chars_min=min_c,
            target_chars_max=max_c,
            target_chars_hard_max=hard_c,
            appellation=appellation,
            biz_type=biz_type,
            biz_subtype=biz_subtype,
            biz_detail=biz_detail,
            max_tokens=max_tokens,
            context_truncated=context_truncated,
            version=prompt_version,
        )
    else:
        rendered = render_chapter_write(
            chapter_path=node_path or node_title,
            chapter_title=node_title,
            write_settings=write_settings,
            plan_excerpt=plan_ctx,
            tender_context=parse_ctx,
            score_items=score_body or "（无）",
            knowledge_context=knowledge_ctx,
            format_contract=format_contract,
            target_chars_min=min_c,
            target_chars_max=max_c,
            target_chars_hard_max=hard_c,
            appellation=appellation,
            biz_type=biz_type,
            biz_subtype=biz_subtype,
            biz_detail=biz_detail,
            max_tokens=max_tokens,
            context_truncated=context_truncated,
            version=prompt_version,
        )

    return _ChapterPrepared(
        rendered=rendered,
        resolved=resolved,
        operation="rewrite_chapter" if rewrite else "write_chapter",
        knowledge_hits=knowledge_hits,
        knowledge_fragments=knowledge_fragments,
        knowledge_retrieval_mode=knowledge_retrieval_mode,
        knowledge_unused_reason=knowledge_unused_reason,
        retriever_version=knowledge_match.retriever_version or RETRIEVER_VERSION,
        fact_allowlist=fact_allowlist,
        write_meta=write_meta,
        target_words=target_words,
        prior_text=prior_text,
        rewrite=rewrite,
        node_title=node_title,
        chapter_id=chapter.id,
        user_id=user_id,
        project_id=project_id,
        job_id=job_id,
        score_names=score_names,
    )


def _invoke_chapter_llm(
    *,
    rendered: RenderedPrompt,
    resolved: ResolvedLlm,
    should_abort=None,
    on_delta=None,
) -> LlmResult:
    """纯 HTTP 调用，可供线程池并行；不触碰主线程 DB Session。"""
    from app.integrations.llm.structured_chat import chat_structured_stream

    # 章节正文为自由 Markdown：关 thinking，不开 JSON
    return chat_structured_stream(
        messages=list(rendered.messages),
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        temperature=rendered.temperature,
        max_tokens=rendered.max_tokens,
        on_delta=on_delta,
        should_abort=should_abort,
        want_json=False,
        disable_thinking=True,
    )


def _record_chapter_invoke_failure(db: Session, prepared: _ChapterPrepared) -> None:
    actor = db.get(User, prepared.user_id)
    record_usage(
        db,
        user_id=prepared.user_id,
        username=actor.username if actor else None,
        project_id=prepared.project_id,
        job_id=prepared.job_id,
        provider=prepared.resolved.model_ref,
        model=prepared.resolved.model_id,
        operation=prepared.operation,
        status="failed",
        error_code="llm_error",
        prompt_key=prepared.rendered.key,
        prompt_version=prepared.rendered.version,
        rendered_prompt_hash=prepared.rendered.prompt_hash,
        input_chars=prepared.rendered.input_chars,
        requested_max_tokens=prepared.rendered.max_tokens,
        context_truncated=prepared.rendered.context_truncated,
        industry_profile=prepared.rendered.industry_profile_version,
    )


def _finalize_chapter_generation(
    db: Session,
    prepared: _ChapterPrepared,
    llm_out: LlmResult,
) -> ChapterGenerateResult:
    rendered = prepared.rendered
    resolved = prepared.resolved

    # finish_reason=length / incomplete_stream 不得发布；用量记失败
    finish = (llm_out.finish_reason or "").strip().lower()
    if finish in ("length", "incomplete_stream"):
        _record_chapter_usage(
            db, prepared, llm_out, status="failed", error_code="finish_length"
        )
        raise LlmError(
            "模型输出不完整（finish_reason="
            f"{llm_out.finish_reason}），正文未发布"
        )

    content = llm_out.content or ""
    repair_count = 0
    repair_metrics: dict = {}
    chapter_score_cov = _chapter_score_coverage(content, prepared.score_names)
    quality = _chapter_quality_flags(
        content,
        prepared.node_title,
        prepared.target_words,
        write_meta=prepared.write_meta,
        finish_reason=llm_out.finish_reason,
        prior_content=prepared.prior_text if prepared.rewrite else None,
        rewrite=prepared.rewrite,
        fact_allowlist=prepared.fact_allowlist,
        repair_count=repair_count,
        score_coverage=chapter_score_cov,
    )
    # 仅可修复问题时尝试一次定向修复
    if quality.get("status") == "failed":
        from app.domains.chapters.validators import ChapterMarkdownValidation

        probe = ChapterMarkdownValidation(
            status=quality.get("status") or "failed",
            flags=list(quality.get("flags") or []),
            repair_count=repair_count,
        )
        if is_repairable_only(probe):
            try:
                _lo, _hi, hard_cap = target_char_bounds(int(prepared.target_words or 0))
                repair_out = _attempt_markdown_repair(
                    resolved=resolved,
                    content=content,
                    flags=list(quality.get("flags") or []),
                    node_title=prepared.node_title,
                    max_tokens=rendered.max_tokens,
                    target_words=int(prepared.target_words or 0),
                    hard_max_chars=hard_cap,
                )
                content = (repair_out.content or "").strip()
                repair_count = 1
                _record_chapter_usage(
                    db,
                    prepared,
                    repair_out,
                    status="succeeded",
                    operation="repair_chapter",
                )
                repair_metrics = {
                    "repair_prompt_tokens": repair_out.usage.prompt_tokens,
                    "repair_completion_tokens": repair_out.usage.completion_tokens,
                    "repair_total_tokens": repair_out.usage.total_tokens,
                    "repair_duration_ms": repair_out.duration_ms,
                }
                chapter_score_cov = _chapter_score_coverage(content, prepared.score_names)
                quality = _chapter_quality_flags(
                    content,
                    prepared.node_title,
                    prepared.target_words,
                    write_meta=prepared.write_meta,
                    finish_reason=None,
                    prior_content=prepared.prior_text if prepared.rewrite else None,
                    rewrite=prepared.rewrite,
                    fact_allowlist=prepared.fact_allowlist,
                    repair_count=repair_count,
                    score_coverage=chapter_score_cov,
                )
            except LlmError:
                _record_chapter_usage(
                    db, prepared, llm_out, status="failed", error_code="repair_failed"
                )
                raise
            except Exception as exc:  # noqa: BLE001
                _record_chapter_usage(
                    db, prepared, llm_out, status="failed", error_code="repair_failed"
                )
                raise LlmError(f"定向修复失败：{exc}") from exc

    if quality.get("status") == "failed":
        _record_chapter_usage(
            db, prepared, llm_out, status="failed", error_code="quality_failed"
        )
        raise LlmError(
            "正文校验未通过：" + "；".join(quality.get("flags") or ["unknown"])
        )

    _record_chapter_usage(db, prepared, llm_out, status="succeeded")

    metrics = {
        "model_ref": resolved.model_ref,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        "ttft_ms": llm_out.ttft_ms,
        "duration_ms": llm_out.duration_ms,
        "finish_reason": llm_out.finish_reason,
        "retries": llm_out.retries,
        "tokens_per_sec": tokens_per_sec(llm_out.usage.total_tokens, llm_out.duration_ms),
        "est_cost_cny": estimate_cost_cny(
            model=resolved.model_id,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
        ),
        "prompt_tokens": llm_out.usage.prompt_tokens,
        "completion_tokens": llm_out.usage.completion_tokens,
        "total_tokens": llm_out.usage.total_tokens,
        "quality": quality,
        "industry_profile_version": rendered.industry_profile_version,
        "repair_count": repair_count,
        **repair_metrics,
    }
    return ChapterGenerateResult(
        content=content,
        knowledge_hits=prepared.knowledge_hits,
        metrics=metrics,
        fragments=prepared.knowledge_fragments,
        retrieval_mode=prepared.knowledge_retrieval_mode,
        unused_reason=prepared.knowledge_unused_reason
        if not prepared.knowledge_fragments
        else None,
        retriever_version=prepared.retriever_version,
    )


def _generate_chapter_content(
    db: Session,
    *,
    user_id: str,
    project_id: str,
    chapter: Chapter,
    node_title: str,
    model_ref_override: str | None,
    rewrite: bool,
    claim: ExecutionClaim | None = None,
    job_id: str | None = None,
    outline_node_id: str | None = None,
    node_path: str | None = None,
    nodes_map: dict[str, OutlineNode] | None = None,
    shared_resolved: ResolvedLlm | None = None,
    shared_parse_ctx: str | None = None,
    shared_plan_ctx: str | None = None,
    prompt_version: str | None = None,
    snapshot_biz_type: str | None = None,
    snapshot_biz_subtype: str | None = None,
    snapshot_biz_detail: str | None = None,
    use_snapshot_biz: bool = False,
    should_abort=None,
    rewrite_requirements: str = "",
) -> ChapterGenerateResult:
    prepared = _prepare_chapter_generation(
        db,
        user_id=user_id,
        project_id=project_id,
        chapter=chapter,
        node_title=node_title,
        model_ref_override=model_ref_override,
        rewrite=rewrite,
        job_id=job_id,
        outline_node_id=outline_node_id,
        node_path=node_path,
        nodes_map=nodes_map,
        shared_resolved=shared_resolved,
        shared_parse_ctx=shared_parse_ctx,
        shared_plan_ctx=shared_plan_ctx,
        prompt_version=prompt_version,
        snapshot_biz_type=snapshot_biz_type,
        snapshot_biz_subtype=snapshot_biz_subtype,
        snapshot_biz_detail=snapshot_biz_detail,
        use_snapshot_biz=use_snapshot_biz,
        rewrite_requirements=rewrite_requirements,
    )
    last_commit_len = 0
    last_commit_at = time.monotonic()

    def _commit_partial(accumulated: str) -> None:
        """串行路径流式只推 SSE；正式 content_md 仅在成功后由调用方写入。"""
        nonlocal last_commit_len, last_commit_at
        now = time.monotonic()
        grew = len(accumulated) - last_commit_len
        if grew < STREAM_COMMIT_MIN_CHARS and (now - last_commit_at) < STREAM_COMMIT_MIN_SEC:
            return
        last_commit_len = len(accumulated)
        last_commit_at = now
        if job_id and claim is not None:
            job_row = db.get(Job, job_id)
            if job_row is not None:
                tail = accumulated[-1200:] if len(accumulated) > 1200 else accumulated
                publish_job_progress(
                    db,
                    job_row,
                    {
                        "stream": prepared.operation,
                        "chapter_id": prepared.chapter_id,
                        "chars": len(accumulated),
                        "stream_text": tail,
                    },
                    claim=claim,
                )

    abort_fn = should_abort
    if abort_fn is None and job_id:
        abort_fn = _make_job_id_abort(job_id)

    try:
        llm_out = _invoke_chapter_llm(
            rendered=prepared.rendered,
            resolved=prepared.resolved,
            on_delta=_commit_partial,
            should_abort=abort_fn,
        )
    except LlmCancelled as exc:
        _record_chapter_invoke_failure(db, prepared)
        raise ChapterJobError(USER_CANCEL_MESSAGE) from exc
    except LlmError:
        _record_chapter_invoke_failure(db, prepared)
        raise
    return _finalize_chapter_generation(db, prepared, llm_out)


def _chapter_length_stats(
    db: Session,
    project_id: str,
    outline_node_ids: list[str],
) -> dict:
    """对比叶子目标字数与已落库正文字符数，供事后告警（非硬截断）。"""
    if not outline_node_ids:
        return {
            "length_target_total": 0,
            "length_actual_total": 0,
            "length_overshoot_ratio": 0.0,
            "length_exceed_count": 0,
            "length_leaf_count": 0,
        }
    from sqlalchemy import select

    nodes = {
        n.id: n
        for n in db.scalars(
            select(OutlineNode).where(
                OutlineNode.project_id == project_id,
                OutlineNode.id.in_(outline_node_ids),
            )
        )
    }
    chapters = {
        c.outline_node_id: c
        for c in db.scalars(
            select(Chapter).where(
                Chapter.project_id == project_id,
                Chapter.outline_node_id.in_(outline_node_ids),
            )
        )
    }
    target_total = 0
    actual_total = 0
    exceed = 0
    leaf_count = 0
    for nid in outline_node_ids:
        node = nodes.get(nid)
        chapter = chapters.get(nid)
        if node is None or chapter is None:
            continue
        text = (chapter.content_md or "").strip()
        if not text:
            continue
        leaf_count += 1
        target = int(node.target_words or 0)
        # 与前端 countContentChars 对齐：去空白后计字
        actual = len("".join(text.split()))
        target_total += target
        actual_total += actual
        if target > 0 and actual > target:
            exceed += 1
    overshoot = 0.0
    if target_total > 0:
        overshoot = round((actual_total / target_total) - 1.0, 4)
    return {
        "length_target_total": target_total,
        "length_actual_total": actual_total,
        "length_overshoot_ratio": overshoot,
        "length_exceed_count": exceed,
        "length_leaf_count": leaf_count,
    }


def handle_write_chapters(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    try:
        snapshot = resolve_job_prompt_snapshot(payload, "chapter.write")
    except PromptVersionUnavailableError as exc:
        raise ChapterJobError(exc.message) from exc
    node_ids: list[str] | None = payload.get("node_ids")
    force = bool(payload.get("force"))
    model_ref_override = payload.get("model_ref")

    outline_repo = OutlineRepository(db)
    flat = outline_repo.list_flat(project_id)
    if not flat:
        raise ChapterJobError("方案目录为空，无法编写章节")

    nodes_map = {n.id: n for n in flat}
    leaves = leaf_outline_nodes(flat)
    if node_ids:
        allowed = {n.id for n in leaves}
        target_nodes = [nodes_map[nid] for nid in node_ids if nid in allowed]
        if not target_nodes:
            raise ChapterJobError("未找到可编写的叶子章节")
    else:
        target_nodes = leaves

    chapter_repo = ChapterRepository(db)
    chapter_repo.ensure_for_leaves(project_id, leaves)
    chapters = chapter_repo.list_by_outline_nodes(project_id, [n.id for n in target_nodes])
    by_node = {c.outline_node_id: c for c in chapters}

    # Job 级一次准备：provider + 规划/解析上下文
    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = (
        (defaults.write_model_ref or defaults.plan_model_ref) if defaults else None
    )
    try:
        shared_resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        raise ChapterJobError(exc.message) from exc
    shared_parse_ctx = build_parse_context(
        db, project_id, md_limit=PARSE_SNIPPET_LIMIT, purpose="chapter"
    )
    shared_plan_ctx = _load_plan_md(db, project_id)

    written = 0
    errors: list[str] = []
    knowledge_hits_by_chapter: dict[str, list[dict[str, str]]] = {}
    chapter_metrics: list[dict] = []
    quality_flag_counts: dict[str, int] = {}
    prev_status_by_chapter: dict[str, str] = {}
    job_t0 = time.monotonic()

    def _revert_generating_chapters() -> None:
        for ch in by_node.values():
            if ch.status == ChapterStatus.GENERATING.value:
                ch.status = prev_status_by_chapter.get(ch.id, ChapterStatus.EMPTY.value)
        db.commit()

    work_items: list[tuple] = []
    for node in target_nodes:
        chapter = by_node.get(node.id)
        if chapter is None:
            continue
        if (
            not force
            and (
                getattr(chapter, "locked_from_proposal", False)
                or (
                    chapter.status
                    in (
                        ChapterStatus.DONE.value,
                        ChapterStatus.DRAFT.value,
                    )
                    and (chapter.content_md or "").strip()
                )
            )
        ):
            continue
        work_items.append((node, chapter))

    parallelism = _llm_job_parallelism()

    def _persist_generated(node, chapter, gen: ChapterGenerateResult, expected_version: int) -> bool:
        """版本校验通过后落库；返回是否成功写入。LeaseLost 直接抛出。"""
        nonlocal written
        content = gen.content
        kb_hits = gen.knowledge_hits
        metrics = gen.metrics
        try:
            require_publish(db, job, claim)
        except LeaseLostError as lease_exc:
            _revert_generating_chapters()
            raise ChapterJobError(lease_exc.message) from lease_exc
        db.refresh(chapter)
        if int(chapter.version or 1) != expected_version:
            chapter.status = prev_status_by_chapter.get(
                chapter.id, ChapterStatus.EMPTY.value
            )
            db.commit()
            errors.append(f"「{node.title}」：正文版本已变更，已跳过覆盖")
            return False
        chapter.content_md = content
        chapter.model_used = str(metrics.get("model_ref") or "") or None
        # 按最新上下文（含已确认事实）重新生成，解除事实变更标记
        chapter.content_stale = False
        # 兼容窗：hits 由证据片段推导（无片段时为空数组）
        chapter.knowledge_hits_json = (
            _serialize_knowledge_hits_from_fragments(gen.fragments)
            if gen.fragments
            else _serialize_knowledge_hits(kb_hits)
        )
        chapter.status = ChapterStatus.DRAFT.value
        chapter.version += 1
        from app.domains.images.refs import sync_chapter_image_refs

        sync_chapter_image_refs(db, chapter.id, content)
        _publish_knowledge_evidence(
            db,
            chapter=chapter,
            job_id=job.id,
            fragments=gen.fragments,
            retrieval_mode=gen.retrieval_mode,
            unused_reason=gen.unused_reason,
            retriever_version=gen.retriever_version,
        )
        db.commit()
        written += 1
        knowledge_hits_by_chapter[chapter.id] = [
            {"id": h.id, "title": h.title} for h in kb_hits
        ]
        q_result = metrics.get("quality") or {}
        q_flags = list(q_result.get("flags") or [])
        for flag in q_flags:
            quality_flag_counts[flag] = quality_flag_counts.get(flag, 0) + 1
        chapter_metrics.append(
            {
                "chapter_id": chapter.id,
                **metrics,
                "quality_flags": q_flags,
                "quality": q_result,
            }
        )
        return True

    def _fail_chapter_isolated(node, chapter, message: str) -> None:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        errors.append(f"「{node.title}」：{message}")

    def _run_serial_item(node, chapter) -> None:
        if _job_cancel_requested(db, job.id):
            _revert_generating_chapters()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        expected_version = int(chapter.version or 1)
        try:
            node_path = _node_path_titles(node, nodes_map)
            gen = _generate_chapter_content(
                db,
                user_id=user_id,
                project_id=project_id,
                chapter=chapter,
                node_title=node.title,
                model_ref_override=model_ref_override,
                rewrite=False,
                claim=claim,
                job_id=job.id,
                outline_node_id=node.id,
                node_path=node_path,
                nodes_map=nodes_map,
                shared_resolved=shared_resolved,
                shared_parse_ctx=shared_parse_ctx,
                shared_plan_ctx=shared_plan_ctx,
                prompt_version=snapshot.version,
                snapshot_biz_type=snapshot.biz_type,
                snapshot_biz_subtype=snapshot.biz_subtype,
                snapshot_biz_detail=snapshot.biz_detail,
                use_snapshot_biz=not snapshot.resolved_at_execution,
            )
            _persist_generated(node, chapter, gen, expected_version)
        except ChapterJobError as exc:
            if _is_cancel_message(exc.message):
                _revert_generating_chapters()
                raise
            # 确定性错误按章隔离，避免整 Job 重试且章节卡在 generating
            if exc.retryable is False:
                _fail_chapter_isolated(node, chapter, exc.message)
                return
            _revert_generating_chapters()
            raise
        except LlmError as exc:
            _fail_chapter_isolated(node, chapter, exc.message)
        except Exception:  # noqa: BLE001
            logger.exception("write chapter failed node=%s", node.id)
            _fail_chapter_isolated(node, chapter, "生成失败")

    # 有界批处理：批内 parallelism>1 时主线程装配、线程池仅 HTTP、主线程落库
    idx = 0
    while idx < len(work_items):
        if _job_cancel_requested(db, job.id):
            _revert_generating_chapters()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        batch = work_items[idx : idx + parallelism]
        idx += parallelism

        for node, chapter in batch:
            prev_status_by_chapter[chapter.id] = chapter.status
            chapter.status = ChapterStatus.GENERATING.value
        db.commit()

        use_parallel = parallelism > 1 and len(batch) > 1
        if not use_parallel:
            for node, chapter in batch:
                _run_serial_item(node, chapter)
            continue

        prepared_batch: list[tuple] = []
        for node, chapter in batch:
            node_path = _node_path_titles(node, nodes_map)
            try:
                prepared = _prepare_chapter_generation(
                    db,
                    user_id=user_id,
                    project_id=project_id,
                    chapter=chapter,
                    node_title=node.title,
                    model_ref_override=model_ref_override,
                    rewrite=False,
                    job_id=job.id,
                    outline_node_id=node.id,
                    node_path=node_path,
                    nodes_map=nodes_map,
                    shared_resolved=shared_resolved,
                    shared_parse_ctx=shared_parse_ctx,
                    shared_plan_ctx=shared_plan_ctx,
                    prompt_version=snapshot.version,
                    snapshot_biz_type=snapshot.biz_type,
                    snapshot_biz_subtype=snapshot.biz_subtype,
                    snapshot_biz_detail=snapshot.biz_detail,
                    use_snapshot_biz=not snapshot.resolved_at_execution,
                )
            except ChapterJobError as exc:
                if _is_cancel_message(exc.message):
                    _revert_generating_chapters()
                    raise
                if exc.retryable is False:
                    _fail_chapter_isolated(node, chapter, exc.message)
                    continue
                _revert_generating_chapters()
                raise
            prepared_batch.append(
                (node, chapter, prepared, int(chapter.version or 1))
            )

        if not prepared_batch:
            continue

        logger.info(
            "write_chapters parallel batch=%s workers=%s project=%s",
            len(prepared_batch),
            parallelism,
            project_id,
        )
        abort_fn = _make_job_id_abort(job.id)
        pool = ThreadPoolExecutor(max_workers=parallelism)
        try:
            futures = {
                pool.submit(
                    _invoke_chapter_llm,
                    rendered=prepared.rendered,
                    resolved=prepared.resolved,
                    should_abort=abort_fn,
                ): i
                for i, (_n, _c, prepared, _ev) in enumerate(prepared_batch)
            }
            for fut in as_completed(futures):
                if _job_cancel_requested(db, job.id):
                    _revert_generating_chapters()
                    raise ChapterJobError(USER_CANCEL_MESSAGE)
                i = futures[fut]
                node, chapter, prepared, expected_version = prepared_batch[i]
                try:
                    llm_out = fut.result()
                except LlmCancelled as exc:
                    _revert_generating_chapters()
                    raise ChapterJobError(USER_CANCEL_MESSAGE) from exc
                except LlmError as exc:
                    _record_chapter_invoke_failure(db, prepared)
                    _fail_chapter_isolated(node, chapter, exc.message)
                    continue
                except Exception:  # noqa: BLE001
                    logger.exception("write chapter failed node=%s", node.id)
                    _fail_chapter_isolated(node, chapter, "生成失败")
                    continue
                try:
                    gen = _finalize_chapter_generation(db, prepared, llm_out)
                    _persist_generated(node, chapter, gen, expected_version)
                except ChapterJobError as exc:
                    if _is_cancel_message(exc.message):
                        _revert_generating_chapters()
                        raise
                    if exc.retryable is False:
                        _fail_chapter_isolated(node, chapter, exc.message)
                        continue
                    _revert_generating_chapters()
                    raise
                except LlmError as exc:
                    _fail_chapter_isolated(node, chapter, exc.message)
                except Exception:  # noqa: BLE001
                    logger.exception("write chapter failed node=%s", node.id)
                    _fail_chapter_isolated(node, chapter, "生成失败")
        finally:
            # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
            pool.shutdown(wait=True, cancel_futures=True)

    if _job_cancel_requested(db, job.id):
        _revert_generating_chapters()
        raise ChapterJobError(USER_CANCEL_MESSAGE)

    if errors and written == 0:
        raise ChapterJobError(
            "章节编写失败：" + "；".join(errors),
            retryable=False,
        )

    coverage = compute_score_coverage(db, project_id)
    length_stats = _chapter_length_stats(db, project_id, [n.id for n in target_nodes])
    job_duration_ms = round((time.monotonic() - job_t0) * 1000, 1)
    result: dict = {
        "project_id": project_id,
        "written": written,
        "write_batch_size": parallelism,
        "llm_parallelism": parallelism,
        "job_duration_ms": job_duration_ms,
        **coverage.to_dict(),
        **length_stats,
    }
    if chapter_metrics:
        result["chapter_metrics"] = chapter_metrics
        result["ttft_ms_avg"] = round(
            sum(m["ttft_ms"] for m in chapter_metrics if m.get("ttft_ms"))
            / max(1, sum(1 for m in chapter_metrics if m.get("ttft_ms"))),
            1,
        )
        result["est_cost_cny"] = round(
            sum(float(m.get("est_cost_cny") or 0) for m in chapter_metrics), 6
        )
    if quality_flag_counts:
        result["quality_flag_counts"] = quality_flag_counts
    if knowledge_hits_by_chapter:
        result["knowledge_hits_by_chapter"] = knowledge_hits_by_chapter
    if errors:
        result["errors"] = errors
    if snapshot.resolved_at_execution:
        result["resolved_at_execution"] = True
    result["prompt_key"] = snapshot.key
    result["prompt_version"] = snapshot.version
    if written > 0:
        result["formal_published"] = True
    return result


def handle_rewrite_chapter(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    try:
        snapshot = resolve_job_prompt_snapshot(payload, "chapter.rewrite")
    except PromptVersionUnavailableError as exc:
        raise ChapterJobError(exc.message) from exc
    chapter_id = payload.get("chapter_id")
    if not chapter_id:
        raise ChapterJobError("Job 缺少 chapter_id")
    rewrite_requirements = ""
    raw_req = payload.get("requirements")
    if isinstance(raw_req, str):
        rewrite_requirements = raw_req.strip()

    chapter_repo = ChapterRepository(db)
    chapter = chapter_repo.get_for_project(project_id, chapter_id)
    if chapter is None:
        raise ChapterJobError("章节不存在")

    flat = OutlineRepository(db).list_flat(project_id)
    nodes_map = {n.id: n for n in flat}
    outline_node = nodes_map.get(chapter.outline_node_id)
    node_title = outline_node.title if outline_node else _node_title(nodes_map, chapter.outline_node_id)
    node_path = _node_path_titles(outline_node, nodes_map) if outline_node else None

    expected_version = int(chapter.version or 1)
    prev_status = chapter.status
    if prev_status == ChapterStatus.GENERATING.value:
        prev_status = (
            ChapterStatus.DRAFT.value
            if (chapter.content_md or "").strip()
            else ChapterStatus.EMPTY.value
        )
    chapter.status = ChapterStatus.GENERATING.value
    db.commit()
    kb_hits: list = []
    metrics: dict = {}

    def _revert_rewrite_generating() -> None:
        chapter.status = prev_status
        db.commit()

    try:
        gen = _generate_chapter_content(
            db,
            user_id=user_id,
            project_id=project_id,
            chapter=chapter,
            node_title=node_title,
            model_ref_override=payload.get("model_ref"),
            rewrite=True,
            claim=claim,
            job_id=job.id,
            outline_node_id=chapter.outline_node_id,
            node_path=node_path,
            nodes_map=nodes_map,
            prompt_version=snapshot.version,
            snapshot_biz_type=snapshot.biz_type,
            snapshot_biz_subtype=snapshot.biz_subtype,
            snapshot_biz_detail=snapshot.biz_detail,
            use_snapshot_biz=not snapshot.resolved_at_execution,
            rewrite_requirements=rewrite_requirements,
        )
        content = gen.content
        kb_hits = gen.knowledge_hits
        metrics = gen.metrics
        if _job_cancel_requested(db, job.id):
            _revert_rewrite_generating()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        try:
            require_publish(db, job, claim)
        except LeaseLostError as exc:
            _revert_rewrite_generating()
            raise ChapterJobError(exc.message) from exc
        db.refresh(chapter)
        if int(chapter.version or 1) != expected_version:
            chapter.status = (
                ChapterStatus.DRAFT.value
                if (chapter.content_md or "").strip()
                else ChapterStatus.EMPTY.value
            )
            db.commit()
            raise ChapterJobError("正文版本已变更，已取消发布", retryable=False)
        chapter.content_md = content
        chapter.model_used = str(metrics.get("model_ref") or "") or None
        # 按最新上下文（含已确认事实）重新生成，解除事实变更标记
        chapter.content_stale = False
        chapter.knowledge_hits_json = (
            _serialize_knowledge_hits_from_fragments(gen.fragments)
            if gen.fragments
            else _serialize_knowledge_hits(kb_hits)
        )
        chapter.status = ChapterStatus.DRAFT.value
        chapter.version += 1
        from app.domains.images.refs import sync_chapter_image_refs

        sync_chapter_image_refs(db, chapter.id, content)
        _publish_knowledge_evidence(
            db,
            chapter=chapter,
            job_id=job.id,
            fragments=gen.fragments,
            retrieval_mode=gen.retrieval_mode,
            unused_reason=gen.unused_reason,
            retriever_version=gen.retriever_version,
        )
        db.commit()
    except LlmError as exc:
        # 正式稿未在流式中改写
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        raise ChapterJobError(exc.message, retryable=False) from exc
    except ChapterJobError as exc:
        # 取消路径已回退；确定性错误置 failed，避免卡在 generating
        if chapter.status == ChapterStatus.GENERATING.value:
            if _is_cancel_message(exc.message):
                _revert_rewrite_generating()
            elif exc.retryable is False:
                chapter.status = ChapterStatus.FAILED.value
                db.commit()
            else:
                _revert_rewrite_generating()
        raise
    except Exception as exc:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        logger.exception("rewrite chapter failed id=%s", chapter_id)
        raise ChapterJobError("章节重写失败") from exc

    q_result = metrics.get("quality") or {}
    out = {
        "chapter_id": chapter_id,
        "chars": len(chapter.content_md),
        "knowledge_hits": [{"id": h.id, "title": h.title} for h in kb_hits],
        "quality_flags": list(q_result.get("flags") or []),
        "quality": q_result,
        **metrics,
    }
    if snapshot.resolved_at_execution:
        out["resolved_at_execution"] = True
    out["formal_published"] = True
    return out
