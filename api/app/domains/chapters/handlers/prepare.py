"""单章撰写的前置准备：解析模型、组装 Prompt 与上下文。"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.domains.chapters.models import Chapter
from app.domains.chapters.validators import collect_fact_allowlist, count_content_chars
from app.domains.knowledge.matching import KnowledgeFragment, RETRIEVER_VERSION
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.plan.chapter_context import (
    assemble_chapter_context,
    ChapterQuery,
    format_chapter_context_compact,
    role_from_project_biz,
)
from app.domains.plan.context import build_parse_context
from app.domains.projects.models import Project
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm.credentials import resolve_llm_for_user, ResolvedLlm
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.chapter import (
    assert_single_request_target,
    chapter_max_tokens_for_chars,
    format_contract_from_write_meta,
    render_chapter_rewrite,
    render_chapter_write,
    rewrite_char_bounds_from_prior,
    target_char_bounds,
)
from app.domains.chapters.handlers.common import ChapterJobError, PARSE_SNIPPET_LIMIT
from app.domains.chapters.handlers.context import (
    _chapter_score_names_from_body,
    _chapter_score_prompt_section,
    _effective_score_refs,
    _l1_outline_node,
    _load_l1_direction_content,
    _load_plan_md,
    _load_write_meta,
    _resolve_appellation,
    _slice_plan_for_chapter,
    _tech_body_score_refs,
    _write_meta_prompt_section,
    ENG_PLAN_PREFIX_LIMIT,
    KNOWLEDGE_CONTEXT_LIMIT,
    PLAN_SLICE_LIMIT,
    REWRITE_PRIOR_LIMIT,
    SCORE_SECTION_LIMIT,
)
from app.domains.chapters.handlers.knowledge_evidence import _resolve_knowledge_match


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
