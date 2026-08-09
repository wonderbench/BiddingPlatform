"""章节 Job 处理器。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.chapters.enums import ChapterStatus
from app.domains.chapters.models import Chapter, ChapterKnowledgeEvidence
from app.domains.chapters.repository import ChapterRepository, leaf_outline_nodes
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import LeaseLostError, assert_can_publish
from app.domains.jobs.progress import publish_job_progress
from app.domains.knowledge.matching import (
    RETRIEVER_VERSION,
    KnowledgeFragment,
    KnowledgeMatchResult,
    match_knowledge_excerpts,
)
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import resolve_scores_by_refs
from app.domains.plan.context import build_parse_context
from app.domains.plan.models import WritingPlan
from app.domains.projects.models import Project
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import LlmError
from app.integrations.llm.credentials import resolve_llm_for_user, ResolvedLlm
from app.integrations.llm import openai_compat
from app.integrations.llm.cost_estimate import estimate_cost_cny, tokens_per_sec
from app.integrations.llm.prompts.chapter import (
    chapter_max_tokens_for_target,
    render_chapter_rewrite,
    render_chapter_write,
)
from app.integrations.llm.prompts.fence import fence_untrusted
from app.domains.outline.score_coverage import compute_score_coverage

logger = logging.getLogger(__name__)

PLAN_EXCERPT_LIMIT = 1600
PLAN_SLICE_LIMIT = 1200
PARSE_SNIPPET_LIMIT = 1600
REWRITE_PRIOR_LIMIT = 6000
# 流式撰写：正文增量落库阈值（字数或时间）— 优先可见进度
STREAM_COMMIT_MIN_CHARS = 120
STREAM_COMMIT_MIN_SEC = 0.35
# 同 Job 内有界并发：并行 LLM，写库仍串行（SQLite）
WRITE_PARALLELISM = 2

# 知识区优先级与禁搬规则（短中文）
KNOWLEDGE_PRIORITY_RULES = (
    "招标文件和当前项目事实 > 用户明确要求 > 项目规划/评分点 > 知识库资料\n"
    "知识库只提供规范条文、方法和专业表述；"
    "不得搬运历史项目名称、业主、人员、数量、工期和承诺"
)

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
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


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


def _slice_plan_for_chapter(plan_md: str, title: str, path: str) -> str:
    """优先截取与本章标题/路径末段相关的规划段落，否则退回规划开头。"""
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
    if len(text) > PLAN_EXCERPT_LIMIT:
        return text[:PLAN_EXCERPT_LIMIT] + "\n…（规划已截断）"
    return text


def _chapter_quality_flags(content: str, title: str, target_words: int) -> list[str]:
    """软质量标记：仅写入 Job result，不拦截、不改写正文。"""
    flags: list[str] = []
    text = content or ""
    actual = len("".join(text.split()))
    # 软告警：仅计量超标，不截断正文、不阻断导出
    if target_words > 0 and actual > int(target_words * 1.2):
        flags.append("overshoot_gt_120")

    title_norm = (title or "").strip()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = _ATX_HEADING_LINE.match(stripped)
        if match:
            heading = match.group(2).strip()
            heading_norm = _LEADING_NUM_RE.sub("", heading).strip()
            if title_norm and (
                heading == title_norm
                or heading_norm == title_norm
                or heading_norm == _LEADING_NUM_RE.sub("", title_norm).strip()
            ):
                flags.append("leading_heading_eq_title")
        break

    if "若干" in text:
        flags.append("placeholder_若干")
    if "相关规定" in text:
        flags.append("placeholder_相关规定")
    return flags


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
    matched = resolve_scores_by_refs(raw_scores, score_refs)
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


def _job_cancel_requested(db: Session, job_id: str) -> bool:
    """从 DB 刷新后检查协作取消标记（仅在叶子循环间隙生效）。"""
    row = db.get(Job, job_id)
    if row is None:
        return False
    db.refresh(row)
    return bool(row.cancel_requested)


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


def _generate_chapter_content(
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
    shared_resolved: ResolvedLlm | None = None,
    shared_parse_ctx: str | None = None,
    shared_plan_ctx: str | None = None,
) -> ChapterGenerateResult:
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
        else build_parse_context(db, project_id, md_limit=PARSE_SNIPPET_LIMIT)
    )
    plan_src = shared_plan_ctx if shared_plan_ctx is not None else _load_plan_md(db, project_id)
    path_for_slice = node_path or node_title
    plan_ctx = _slice_plan_for_chapter(plan_src, node_title, path_for_slice)
    score_refs: list[str] | None = None
    target_words = 0
    write_meta: dict | None = None
    if outline_node_id:
        outline_node = db.get(OutlineNode, outline_node_id)
        if outline_node is not None:
            score_refs = OutlineRepository.loads_score_refs(outline_node.score_refs_json)
            target_words = int(outline_node.target_words or 0)
            write_meta = _load_write_meta(outline_node.write_meta_json)
    score_section = _chapter_score_prompt_section(db, project_id, score_refs)
    meta_section = _write_meta_prompt_section(write_meta)
    score_query_text = score_section.replace("## 本章须响应的评分点\n", "").strip() or None
    project = db.get(Project, project_id)
    knowledge_match = _resolve_knowledge_match(
        db,
        project=project,
        outline_node_id=outline_node_id,
        node_title=node_title,
        score_query_text=score_query_text,
    )
    knowledge_ctx = (knowledge_match.text or "").strip()
    knowledge_hits = knowledge_match.hits
    knowledge_fragments = list(knowledge_match.fragments)
    knowledge_retrieval_mode = knowledge_match.retrieval_mode or "auto"
    knowledge_unused_reason = knowledge_match.unused_reason
    length_hint = (
        f"本章目标篇幅约 {target_words} 字，请控制在约 90%–110%，最高不超过 120%；禁止无谓注水。"
        if target_words > 0
        else ""
    )
    prior_content = (chapter.content_md or "") if rewrite else ""
    prior_section = ""
    if rewrite and prior_content.strip():
        prior_text = prior_content.strip()
        if len(prior_text) > REWRITE_PRIOR_LIMIT:
            prior_text = prior_text[:REWRITE_PRIOR_LIMIT] + "\n…（原文已截断）"
        prior_section = (
            "## 原章节正文（请在此基础上重写，保留有效内容并改进不足）\n"
            f"{prior_text}\n\n"
        )
    system_tail = ""
    if score_section:
        system_tail += "必须逐项回应用户消息中「本章须响应的评分点」所列条目，勿遗漏关键要求。"
    if meta_section:
        system_tail += "同时遵守「本章写作设置」中的方向、要求与文风约束。"
    if rewrite and prior_section:
        system_tail += "重写须对照「原章节正文」改进，勿无视原文另起炉灶。"
    if target_words > 0:
        system_tail += length_hint
    if knowledge_ctx:
        system_tail += "遵守知识资料优先级与禁搬规则；无真实摘录时勿臆造规范条文。"

    path_section = f"## 章节路径\n{node_path}\n\n" if node_path else ""
    # 无真实片段时整段省略知识区，不写空围栏
    knowledge_section = ""
    if knowledge_ctx:
        knowledge_section = (
            "## 知识库摘录（仅作规范与方法参考）\n"
            f"{KNOWLEDGE_PRIORITY_RULES}\n"
            f"{fence_untrusted(knowledge_ctx, name='knowledge')}\n\n"
        )
    user_content = (
        path_section
        + f"## 章节标题\n{node_title}\n\n"
        f"## 写作规划摘录\n{fence_untrusted(plan_ctx, name='plan')}\n\n"
        f"## 招文与解析摘录\n{fence_untrusted(parse_ctx, name='parse')}\n\n"
        + (f"{score_section}\n\n" if score_section else "")
        + (f"{meta_section}\n\n" if meta_section else "")
        + knowledge_section
        + prior_section
        + (f"## 目标字数\n约 {target_words} 字\n\n" if target_words > 0 else "")
        + ("请重写本章正文。" if rewrite else "请撰写本章正文。")
    )
    max_tokens = chapter_max_tokens_for_target(target_words)
    if rewrite:
        rendered = render_chapter_rewrite(
            user_content=user_content,
            system_tail=system_tail,
            max_tokens=max_tokens,
        )
    else:
        rendered = render_chapter_write(
            user_content=user_content,
            system_tail=system_tail,
            max_tokens=max_tokens,
        )
    messages = list(rendered.messages)
    operation = "rewrite_chapter" if rewrite else "write_chapter"
    chapter_id = chapter.id
    last_commit_len = 0
    last_commit_at = time.monotonic()

    def _commit_partial(accumulated: str) -> None:
        """流式只推 SSE；正式 content_md 仅在 Job 成功后由调用方写入。"""
        nonlocal last_commit_len, last_commit_at
        now = time.monotonic()
        grew = len(accumulated) - last_commit_len
        if grew < STREAM_COMMIT_MIN_CHARS and (now - last_commit_at) < STREAM_COMMIT_MIN_SEC:
            return
        last_commit_len = len(accumulated)
        last_commit_at = now
        if job_id:
            job_row = db.get(Job, job_id)
            if job_row is not None:
                tail = accumulated[-1200:] if len(accumulated) > 1200 else accumulated
                publish_job_progress(
                    db,
                    job_row,
                    {
                        "stream": operation,
                        "chapter_id": chapter_id,
                        "chars": len(accumulated),
                        "stream_text": tail,
                    },
                )

    try:
        llm_out = openai_compat.chat_stream(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
            temperature=rendered.temperature,
            max_tokens=rendered.max_tokens,
            on_delta=_commit_partial,
        )
    except LlmError:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job_id,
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
        raise

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job_id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation=operation,
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
        duration_ms=llm_out.duration_ms,
        ttft_ms=llm_out.ttft_ms,
        est_cost_cny=estimate_cost_cny(
            model=resolved.model_id,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
        ),
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        retries=llm_out.retries,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(llm_out.content or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
    )
    # 审计字段写入 metrics，由调用方在 db.refresh 之后落到章节行（避免被版本校验 refresh 冲掉）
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
    }
    return ChapterGenerateResult(
        content=llm_out.content,
        knowledge_hits=knowledge_hits,
        metrics=metrics,
        fragments=knowledge_fragments,
        retrieval_mode=knowledge_retrieval_mode,
        unused_reason=knowledge_unused_reason if not knowledge_fragments else None,
        retriever_version=knowledge_match.retriever_version or RETRIEVER_VERSION,
    )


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


def handle_write_chapters(db: Session, job: Job) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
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
    shared_parse_ctx = build_parse_context(db, project_id, md_limit=PARSE_SNIPPET_LIMIT)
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
            and chapter.status
            in (
                ChapterStatus.DONE.value,
                ChapterStatus.DRAFT.value,
            )
            and (chapter.content_md or "").strip()
        ):
            continue
        work_items.append((node, chapter))

    # 有界并发：按批处理（当前 SQLite 同 Session 下串行 LLM；批大小预留扩展）
    idx = 0
    while idx < len(work_items):
        if _job_cancel_requested(db, job.id):
            _revert_generating_chapters()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        batch = work_items[idx : idx + WRITE_PARALLELISM]
        idx += WRITE_PARALLELISM

        for node, chapter in batch:
            prev_status_by_chapter[chapter.id] = chapter.status
            chapter.status = ChapterStatus.GENERATING.value
        db.commit()

        for node, chapter in batch:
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
                    job_id=job.id,
                    outline_node_id=node.id,
                    node_path=node_path,
                    shared_resolved=shared_resolved,
                    shared_parse_ctx=shared_parse_ctx,
                    shared_plan_ctx=shared_plan_ctx,
                )
                content = gen.content
                kb_hits = gen.knowledge_hits
                metrics = gen.metrics
                try:
                    assert_can_publish(
                        db, job, claim_generation=int(job.claim_generation or 0)
                    )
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
                    continue
                chapter.content_md = content
                chapter.model_used = str(metrics.get("model_ref") or "") or None
                # 兼容窗：hits 由证据片段推导（无片段时为空数组）
                chapter.knowledge_hits_json = _serialize_knowledge_hits_from_fragments(
                    gen.fragments
                ) if gen.fragments else _serialize_knowledge_hits(kb_hits)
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
                q_flags = _chapter_quality_flags(
                    content, node.title, int(node.target_words or 0)
                )
                for flag in q_flags:
                    quality_flag_counts[flag] = quality_flag_counts.get(flag, 0) + 1
                chapter_metrics.append(
                    {"chapter_id": chapter.id, **metrics, "quality_flags": q_flags}
                )
            except ChapterJobError:
                raise
            except LlmError as exc:
                chapter.status = ChapterStatus.FAILED.value
                db.commit()
                errors.append(f"「{node.title}」：{exc.message}")
            except Exception:  # noqa: BLE001
                logger.exception("write chapter failed node=%s", node.id)
                chapter.status = ChapterStatus.FAILED.value
                db.commit()
                errors.append(f"「{node.title}」：生成失败")

    if _job_cancel_requested(db, job.id):
        _revert_generating_chapters()
        raise ChapterJobError(USER_CANCEL_MESSAGE)

    if errors and written == 0:
        raise ChapterJobError("章节编写失败：" + "；".join(errors))

    coverage = compute_score_coverage(db, project_id)
    length_stats = _chapter_length_stats(db, project_id, [n.id for n in target_nodes])
    job_duration_ms = round((time.monotonic() - job_t0) * 1000, 1)
    result: dict = {
        "project_id": project_id,
        "written": written,
        # SQLite 同 Session：批大小仅切分循环，LLM 仍串行
        "write_batch_size": WRITE_PARALLELISM,
        "llm_parallelism": 1,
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
    return result


def handle_rewrite_chapter(db: Session, job: Job) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ChapterJobError("Job 缺少 project_id")
    if not user_id:
        raise ChapterJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    chapter_id = payload.get("chapter_id")
    if not chapter_id:
        raise ChapterJobError("Job 缺少 chapter_id")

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
            job_id=job.id,
            outline_node_id=chapter.outline_node_id,
            node_path=node_path,
        )
        content = gen.content
        kb_hits = gen.knowledge_hits
        metrics = gen.metrics
        if _job_cancel_requested(db, job.id):
            _revert_rewrite_generating()
            raise ChapterJobError(USER_CANCEL_MESSAGE)
        try:
            assert_can_publish(db, job, claim_generation=int(job.claim_generation or 0))
        except LeaseLostError as exc:
            _revert_rewrite_generating()
            raise ChapterJobError(exc.message) from exc
        db.refresh(chapter)
        if int(chapter.version or 1) != expected_version:
            chapter.status = ChapterStatus.DRAFT.value
            db.commit()
            raise ChapterJobError("正文版本已变更，已取消发布")
        chapter.content_md = content
        chapter.model_used = str(metrics.get("model_ref") or "") or None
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
        raise ChapterJobError(exc.message) from exc
    except ChapterJobError:
        raise
    except Exception as exc:
        chapter.status = ChapterStatus.FAILED.value
        db.commit()
        logger.exception("rewrite chapter failed id=%s", chapter_id)
        raise ChapterJobError("章节重写失败") from exc

    q_flags = _chapter_quality_flags(
        content,
        node_title,
        int(outline_node.target_words or 0) if outline_node else 0,
    )
    return {
        "chapter_id": chapter_id,
        "chars": len(chapter.content_md),
        "knowledge_hits": [{"id": h.id, "title": h.title} for h in kb_hits],
        "quality_flags": q_flags,
        **metrics,
    }
