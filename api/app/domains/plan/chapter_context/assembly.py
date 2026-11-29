"""章节上下文：按章查询键与上下文包装配。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy import select

from app.core.config import get_settings
from app.domains.parse.evidence_pack import collect_evidence_regions
from app.domains.parse.models import ParseResult
from app.domains.plan.context import extract_hard_facts, format_hard_facts_block
from app.domains.plan.context_budget import assemble_named_blocks
from app.domains.projects.models import Project
from app.domains.plan.chapter_context.matching import (
    _evidence_snippets,
    _filter_overlapping_requirements,
    _filter_overlapping_scores,
    match_plan_section,
    extract_plan_sections,
)
from app.domains.plan.chapter_context.roles import (
    PROJECT_ROLES,
    WORK_OBJECTS,
    infer_project_role,
    infer_work_object,
    role_from_project_biz,
)
from app.domains.plan.chapter_context.text import _clean, _loads

_CHAPTER_CONTEXT_BUDGET = 3500


def _overview_facts_lines(raw: Any) -> list[str]:
    """将 overview.facts（dict 或 list）转为硬事实行。"""
    lines: list[str] = []
    if isinstance(raw, dict):
        for key, val in raw.items():
            if val is None:
                continue
            if isinstance(val, (dict, list)):
                continue
            text = _clean(str(val))
            if not text:
                continue
            label = _clean(str(key))
            lines.append(f"{label}：{text}" if label else text)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                lines.append(_clean(item))
            elif isinstance(item, dict):
                label = _clean(str(item.get("label") or item.get("name") or item.get("key") or ""))
                value = item.get("value") or item.get("text") or item.get("content")
                if value is None:
                    continue
                text = _clean(str(value))
                if not text:
                    continue
                lines.append(f"{label}：{text}" if label else text)
    return lines


def format_chapter_context_compact(
    pack: dict[str, Any],
    *,
    include_plan_section: bool = True,
    include_l1_direction: bool = True,
    include_hard_facts: bool = True,
) -> str:
    """将上下文包压成可嵌入 chapters_payload / 撰写 Prompt 的短文本。"""
    lines: list[str] = []
    role = str(pack.get("project_role") or "").strip()
    obj = str(pack.get("work_object") or "").strip()
    if role or obj:
        lines.append(f"角色={role or '其他'}｜对象={obj or '其他'}")
    keys: tuple[tuple[str, str], ...] = (
        ("plan_section", "规划节"),
        ("l1_direction_md", "编写方向"),
        ("score_details", "相关评分"),
        ("requirements", "相关需求"),
        ("standards", "标准/合同"),
        ("hard_facts", "硬事实"),
    )
    for key, label in keys:
        if key == "plan_section" and not include_plan_section:
            continue
        if key == "l1_direction_md" and not include_l1_direction:
            continue
        if key == "hard_facts" and not include_hard_facts:
            continue
        val = str(pack.get(key) or "").strip()
        if key == "l1_direction_md" and len(val) > 600:
            val = val[:600] + "…"
        if val:
            lines.append(f"{label}：{val}")
    return "\n".join(lines).strip()



def _resolve_outline_query_fields(
    db: Session,
    query: ChapterQuery,
    *,
    nodes_map: dict[str, Any] | None = None,
) -> ChapterQuery:
    """按 outline_node_id / chapter_key 补齐祖先、L1 方向与有效评分引用。"""
    from app.domains.outline.models import OutlineDirection
    from app.domains.outline.repository import OutlineRepository

    title = (query.title or "").strip()
    ancestor_titles = list(query.ancestor_titles or ())
    l1_direction_md = (query.l1_direction_md or "").strip()
    chapter_key = (query.chapter_key or "").strip() or None
    effective_refs = list(query.effective_score_refs or ())
    outline_node_id = (query.outline_node_id or "").strip() or None

    repo = OutlineRepository(db)
    flat = list(nodes_map.values()) if nodes_map else repo.list_flat(query.project_id)
    by_id = {n.id: n for n in flat} if flat else {}

    node = by_id.get(outline_node_id) if outline_node_id else None
    if node is None and chapter_key:
        for n in flat:
            if int(getattr(n, "level", 0) or 0) == 1 and (getattr(n, "chapter_key", None) or "").strip() == chapter_key:
                node = n
                outline_node_id = n.id
                break
    if node is None and title and not outline_node_id:
        for n in flat:
            if (n.title or "").strip() == title:
                node = n
                outline_node_id = n.id
                break

    # 无目录节点时仍可按 chapter_key 取方向正文
    if not l1_direction_md and chapter_key:
        drow = db.scalars(
            select(OutlineDirection).where(
                OutlineDirection.project_id == query.project_id,
                OutlineDirection.chapter_key == chapter_key,
            )
        ).first()
        if drow is not None:
            l1_direction_md = (drow.content_md or "").strip()
            if not title:
                title = (drow.title or "").strip()

    if node is not None:
        if not title:
            title = (node.title or "").strip()
        # 祖先路径
        if not ancestor_titles:
            chain: list[str] = []
            cur = node
            guard = 0
            while cur is not None and guard < 16:
                parent_id = getattr(cur, "parent_id", None)
                if not parent_id:
                    break
                parent = by_id.get(parent_id)
                if parent is None:
                    break
                chain.append((parent.title or "").strip())
                cur = parent
                guard += 1
            ancestor_titles = list(reversed([x for x in chain if x]))
        # L1
        cur = node
        guard = 0
        while cur is not None and int(getattr(cur, "level", 0) or 0) > 1 and guard < 16:
            parent = by_id.get(getattr(cur, "parent_id", None))
            if parent is None:
                break
            cur = parent
            guard += 1
        l1 = cur if cur is not None and int(getattr(cur, "level", 0) or 0) == 1 else None
        if l1 is not None:
            chapter_key = (getattr(l1, "chapter_key", None) or "").strip() or chapter_key
            if not l1_direction_md and chapter_key:
                drow = db.scalars(
                    select(OutlineDirection).where(
                        OutlineDirection.project_id == query.project_id,
                        OutlineDirection.chapter_key == chapter_key,
                    )
                ).first()
                if drow is None:
                    # 标题兜底仅用于历史无 key 数据
                    for d in repo.list_directions(query.project_id):
                        if (d.title or "").strip() == (l1.title or "").strip():
                            drow = d
                            break
                if drow is not None:
                    l1_direction_md = (drow.content_md or "").strip()
        # effective score refs：自身 → 向上继承
        if not effective_refs:
            walk = node
            g = 0
            while walk is not None and g < 16:
                refs = repo.loads_score_refs(getattr(walk, "score_refs_json", None))
                if refs:
                    effective_refs = [str(x) for x in refs if str(x).strip()]
                    break
                parent_id = getattr(walk, "parent_id", None)
                walk = by_id.get(parent_id) if parent_id else None
                g += 1

    return ChapterQuery(
        project_id=query.project_id,
        chapter_key=chapter_key,
        outline_node_id=outline_node_id,
        title=title,
        ancestor_titles=tuple(ancestor_titles),
        l1_direction_md=l1_direction_md,
        effective_score_refs=tuple(effective_refs),
        project_role=query.project_role,
        work_object=query.work_object,
        biz_type=query.biz_type,
        biz_subtype=query.biz_subtype,
        biz_detail=query.biz_detail,
    )


@dataclass(frozen=True)
class ChapterQuery:
    """章级工程上下文唯一查询键；禁止入口内按 sort/标题猜绑方向。"""

    project_id: str
    chapter_key: str | None = None
    outline_node_id: str | None = None
    title: str = ""
    ancestor_titles: tuple[str, ...] = ()
    l1_direction_md: str = ""
    effective_score_refs: tuple[str, ...] = ()
    # 仅用户确认的工程细分；装配器在已有 confirmed role/biz 时不得重猜角色
    project_role: str | None = None
    work_object: str | None = None
    biz_type: str | None = None
    biz_subtype: str | None = None
    biz_detail: str | None = None


def assemble_chapter_context(
    db: Session,
    query: ChapterQuery,
    *,
    plan_text: str | None = None,
    nodes_map: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """唯一装配入口：按 ChapterQuery 产出 ChapterContextPack 字典。"""
    query = _resolve_outline_query_fields(db, query, nodes_map=nodes_map)
    project = db.get(Project, query.project_id)
    row = db.get(ParseResult, query.project_id)
    overview: dict[str, Any] = {}
    scores: Any = []
    md_excerpt = ""
    md_full = ""
    regions: list[dict[str, Any]] = []
    scope: dict[str, Any] | None = None

    biz_type = query.biz_type
    biz_subtype = query.biz_subtype
    biz_detail = query.biz_detail
    if project is not None:
        if biz_type is None:
            biz_type = getattr(project, "biz_type", None)
        if biz_subtype is None:
            biz_subtype = getattr(project, "biz_subtype", None)
        if biz_detail is None:
            biz_detail = getattr(project, "biz_detail", None)

    if row is not None:
        ov = _loads(row.overview_json, {})
        overview = ov if isinstance(ov, dict) else {}
        scores = _loads(row.scores_json, [])
        scope = (
            overview.get("procurement_scope")
            if isinstance(overview.get("procurement_scope"), dict)
            else None
        )
        if row.markdown_path:
            files_root = Path(get_settings().FILES_ROOT)
            md_path = files_root / row.markdown_path
            if md_path.is_file():
                text = md_path.read_text(encoding="utf-8", errors="replace")
                md_full = text[:8000]
                md_excerpt = text[:2400]
                regions = collect_evidence_regions(text)

    title = ""
    if project is not None and (project.title or "").strip():
        title = project.title.strip()
    elif overview:
        raw = overview.get("title") or overview.get("name")
        title = str(raw).strip() if raw else ""

    # 已确认工程类别优先；禁止标题/关键词推断覆盖已确认 biz
    confirmed_biz_role = role_from_project_biz(biz_type, biz_subtype)
    if confirmed_biz_role and confirmed_biz_role in PROJECT_ROLES:
        role = confirmed_biz_role
    else:
        role = (query.project_role or "").strip()
        if role not in PROJECT_ROLES:
            role = ""
        if not role:
            role = infer_project_role(
                project_title=title,
                overview=overview,
                md_excerpt=md_excerpt,
                evidence_regions=regions,
            )
        if not role:
            role = "其他"

    work_object = (query.work_object or "").strip()
    if work_object not in WORK_OBJECTS:
        work_object = infer_work_object(query.title)

    plan_src = plan_text
    if plan_src is None:
        from app.domains.plan.models import WritingPlan

        plan_row = db.get(WritingPlan, query.project_id)
        plan_src = plan_row.content_md if plan_row and plan_row.content_md else ""

    sections = extract_plan_sections(plan_src or "")
    # 章标题优先，祖先路径作轻量相似度补充
    plan_section = match_plan_section(sections, query.title)
    if not plan_section:
        for anc in reversed(query.ancestor_titles):
            plan_section = match_plan_section(sections, anc)
            if plan_section:
                break

    score_details = _filter_overlapping_scores(
        scores,
        chapter_title=query.title,
        work_object=work_object,
        prefer_refs=list(query.effective_score_refs or ()),
    )
    requirements = _filter_overlapping_requirements(
        scope, chapter_title=query.title, work_object=work_object
    )
    standards = _evidence_snippets(
        regions, chapter_title=query.title, work_object=work_object
    )

    summary = str(overview.get("summary") or "") or None
    facts = extract_hard_facts(
        title=title or None,
        summary=summary,
        md_excerpt=md_full or md_excerpt or None,
    )
    for line in _overview_facts_lines(overview.get("facts")):
        if line not in facts:
            facts.append(line)
    facts = facts[:28]
    hard = format_hard_facts_block(facts, purpose="chapter")

    named, _truncated = assemble_named_blocks(
        [
            ("plan_section", plan_section, 1),
            ("score_details", score_details, 2),
            ("requirements", requirements, 3),
            ("hard_facts", hard, 4),
            ("standards", standards, 5),
        ],
        budget=_CHAPTER_CONTEXT_BUDGET,
    )
    return {
        "project_role": role,
        "work_object": work_object,
        "plan_section": named.get("plan_section") or "",
        "score_details": named.get("score_details") or "",
        "requirements": named.get("requirements") or "",
        "standards": named.get("standards") or "",
        "hard_facts": named.get("hard_facts") or "",
        "l1_direction_md": (query.l1_direction_md or "").strip(),
        "chapter_key": query.chapter_key,
        "effective_score_refs": list(query.effective_score_refs),
        "biz_type": biz_type,
        "biz_subtype": biz_subtype,
        "biz_detail": biz_detail,
    }


def build_chapter_context_pack(
    db: Session,
    project_id: str,
    *,
    chapter_title: str,
    plan_text: str,
    project_role: str | None = None,
    nodes_map: dict[str, Any] | None = None,
    chapter_key: str | None = None,
    outline_node_id: str | None = None,
    ancestor_titles: tuple[str, ...] | list[str] | None = None,
    l1_direction_md: str = "",
    effective_score_refs: tuple[str, ...] | list[str] | None = None,
    work_object: str | None = None,
    biz_type: str | None = None,
    biz_subtype: str | None = None,
    biz_detail: str | None = None,
) -> dict[str, Any]:
    """兼容入口：构造 ChapterQuery 后委托 assemble_chapter_context。"""
    project = db.get(Project, project_id)
    role = (project_role or "").strip() or None
    bt = biz_type
    bs = biz_subtype
    bd = biz_detail
    if project is not None:
        if bt is None:
            bt = getattr(project, "biz_type", None)
        if bs is None:
            bs = getattr(project, "biz_subtype", None)
        if bd is None:
            bd = getattr(project, "biz_detail", None)
        if not role:
            role = role_from_project_biz(bt, bs)
    query = ChapterQuery(
        project_id=project_id,
        chapter_key=chapter_key,
        outline_node_id=outline_node_id,
        title=chapter_title or "",
        ancestor_titles=tuple(ancestor_titles or ()),
        l1_direction_md=l1_direction_md or "",
        effective_score_refs=tuple(effective_score_refs or ()),
        project_role=role,
        work_object=work_object,
        biz_type=bt,
        biz_subtype=bs,
        biz_detail=bd,
    )
    return assemble_chapter_context(
        db, query, plan_text=plan_text, nodes_map=nodes_map
    )
