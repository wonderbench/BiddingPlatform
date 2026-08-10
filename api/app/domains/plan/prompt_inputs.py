"""规划/目录 Prompt 输入装配（结构化块 + 预算），供 Job handler 调用。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items
from app.domains.parse.procurement_scope import (
    format_procurement_scope_for_prompt,
    format_requirements_for_prompt,
)
from app.domains.plan.context import (
    extract_hard_facts,
    format_catalog_block,
    format_hard_facts_block,
    format_structured_parse_blocks,
    resolve_catalog_basis,
)
from app.domains.plan.context_budget import (
    DIRECTIONS_CONTEXT_BUDGET,
    OUTLINE_CONTEXT_BUDGET,
    PLAN_CONTEXT_BUDGET,
    assemble_named_blocks,
    assemble_plan_context_parts,
    format_priority_score_details,
    format_score_short_index,
)
from app.domains.projects.models import Project


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


@dataclass(frozen=True)
class ProjectBizSnapshot:
    biz_type: str | None
    biz_subtype: str | None
    biz_detail: str | None


def load_project_biz(db: Session, project_id: str) -> ProjectBizSnapshot:
    project = db.get(Project, project_id)
    if project is None:
        return ProjectBizSnapshot(None, None, None)
    return ProjectBizSnapshot(
        biz_type=project.biz_type,
        biz_subtype=getattr(project, "biz_subtype", None),
        biz_detail=getattr(project, "biz_detail", None),
    )


@dataclass
class PlanPromptInputs:
    project_meta: str
    hard_facts: str
    catalog_basis: str
    score_index: str
    priority_score_details: str
    overview: str
    tender_excerpt: str
    biz: ProjectBizSnapshot
    context_truncated: bool


@dataclass
class DirectionsPromptInputs:
    chapters_payload: str
    plan_excerpt: str
    relevant_context: str
    biz: ProjectBizSnapshot
    context_truncated: bool
    expected: list[tuple[str, str]]  # (chapter_id, title)


@dataclass
class OutlinePromptInputs:
    catalog_basis: str
    directions: str
    plan_excerpt: str
    score_catalog: str
    hard_facts: str
    basis_mode: str
    catalog_lines: list[str]
    chapter_count: int
    score_allowlist: set[str]
    biz: ProjectBizSnapshot
    context_truncated: bool


def _read_md_excerpt(row: ParseResult, *, md_limit: int) -> tuple[str | None, str | None]:
    """返回 (prompt 摘录, 硬事实扫描窗)。"""
    if not row.markdown_path:
        return None, None
    files_root = Path(get_settings().FILES_ROOT)
    md_path = files_root / row.markdown_path
    if not md_path.is_file():
        return None, None
    text = md_path.read_text(encoding="utf-8", errors="replace")
    full = text[:8000]
    excerpt = text[:md_limit]
    if len(text) > md_limit:
        excerpt += "\n…（后文已截断）"
    return excerpt, full


def build_plan_prompt_inputs(db: Session, project_id: str) -> PlanPromptInputs:
    biz = load_project_biz(db, project_id)
    row = db.get(ParseResult, project_id)
    if row is None:
        return PlanPromptInputs(
            project_meta="（暂无解析结果）",
            hard_facts="（无）",
            catalog_basis="（无）",
            score_index="（无）",
            priority_score_details="（无）",
            overview="（无）",
            tender_excerpt="（无）",
            biz=biz,
            context_truncated=False,
        )

    overview = _loads(row.overview_json, {})
    title = None
    summary = None
    lot_label = None
    lot_budget = None
    meta_parts: list[str] = []
    catalog_block = "（无）"
    mode = "score"
    catalog: list[str] = []

    if isinstance(overview, dict):
        raw_title = overview.get("title") or overview.get("name")
        title = str(raw_title).strip() if raw_title else None
        raw_summary = overview.get("summary") or overview.get("desc")
        summary = str(raw_summary) if raw_summary else None
        if title:
            meta_parts.append(f"项目名称：{title}")
        if biz.biz_type:
            meta_parts.append(f"工程类别：{biz.biz_type}")
        lots = overview.get("lots") if isinstance(overview.get("lots"), list) else []
        sel = overview.get("selected_lot_id")
        if sel and lots:
            hit = next((x for x in lots if isinstance(x, dict) and x.get("id") == sel), None)
            if hit:
                name = hit.get("name") or sel
                att = hit.get("attachment") or ""
                lot_label = str(name) + (f"（{att}）" if att else "")
                meta_parts.append(f"写作标段：{lot_label}")
                if hit.get("budget") is not None and str(hit.get("budget")).strip():
                    lot_budget = str(hit.get("budget")).strip()
                    meta_parts.append(f"标段预算金额：{lot_budget} 元")
        mode, catalog = resolve_catalog_basis(overview)
        catalog_block = format_catalog_block(mode, catalog)

    md_excerpt, md_full = _read_md_excerpt(row, md_limit=2000)
    boq_excerpt = str(row.boq_text)[:6000] if getattr(row, "boq_text", None) else None

    # 优先消费结构化 facts / procurement_scope，文首 MD 仅作兜底
    structured_bits: list[str] = []
    if isinstance(overview, dict):
        ov_facts = overview.get("facts") if isinstance(overview.get("facts"), dict) else {}
        if ov_facts:
            for key in (
                "project_name",
                "project_no",
                "purchaser",
                "location",
                "duration",
                "budget",
                "scale",
                "scope",
            ):
                val = ov_facts.get(key)
                if isinstance(val, str) and val.strip():
                    structured_bits.append(f"{key}: {val.strip()}")
            for key in ("standards", "acceptance", "mandatory_constraints"):
                arr = ov_facts.get(key)
                if isinstance(arr, list) and arr:
                    structured_bits.append(
                        f"{key}: " + "；".join(str(x) for x in arr[:8] if str(x).strip())
                    )
        scope_block = format_procurement_scope_for_prompt(
            overview.get("procurement_scope")
            if isinstance(overview.get("procurement_scope"), dict)
            else None,
            purpose="plan",
            limit=36,
        )
        if scope_block:
            structured_bits.append("采购需求：\n" + scope_block)

    facts = extract_hard_facts(
        title=title,
        summary=summary,
        md_excerpt=md_full or md_excerpt,
        lot_label=lot_label,
        lot_budget=lot_budget,
        boq_excerpt=boq_excerpt,
        mileage_scan="\n".join(
            x for x in (summary or "", md_full or md_excerpt or "", boq_excerpt or "") if x
        ),
    )
    scores = _loads(row.scores_json, [])
    score_index = format_score_short_index(scores, limit=500)
    priority = format_priority_score_details(scores, limit=12, detail_limit=120)
    overview_text = (summary or "")[:1600]
    if summary and len(summary) > 1600:
        overview_text += "\n…（概况已截断）"

    hard_block = format_hard_facts_block(facts)
    if structured_bits:
        hard_block = (
            "【解析结构化事实】\n"
            + "\n".join(structured_bits[:40])
            + "\n\n"
            + hard_block
        )

    # 规划路径补否决条款短索引（与 build_parse_context purpose=plan 对齐）
    veto = _loads(row.veto_json, [])
    blocks = format_structured_parse_blocks(
        overview if isinstance(overview, dict) else None,
        scores,
        veto,
        purpose="plan",
    )
    veto_block = blocks.get("veto") or ""
    if veto_block:
        hard_block = hard_block + "\n\n否决/废标条款：\n" + veto_block

    parts, truncated = assemble_plan_context_parts(
        hard_facts=hard_block,
        overview=overview_text or "（无）",
        catalog_basis=catalog_block,
        score_index=score_index or "（无）",
        priority_score_details=priority or "（无）",
        tender_excerpt=md_excerpt or "（无）",
        budget=PLAN_CONTEXT_BUDGET,
    )
    return PlanPromptInputs(
        project_meta="\n".join(meta_parts) if meta_parts else "（无）",
        hard_facts=parts["hard_facts"],
        catalog_basis=parts["catalog_basis"],
        score_index=parts["score_index"],
        priority_score_details=parts["priority_score_details"],
        overview=parts["overview"],
        tender_excerpt=parts["tender_excerpt"],
        biz=biz,
        context_truncated=truncated,
    )


def build_directions_prompt_inputs(
    db: Session,
    project_id: str,
    *,
    chapters: list[tuple[str, str]],
    plan_text: str,
) -> DirectionsPromptInputs:
    """chapters=[(chapter_id, title), ...]。

    每章附带 ChapterContextPack 短文；不再把 plan_text[:2000] 作为共享规划摘录。
    """
    from app.domains.plan.chapter_context import (
        build_chapter_context_pack,
        format_chapter_context_compact,
        role_from_project_biz,
    )

    biz = load_project_biz(db, project_id)
    row = db.get(ParseResult, project_id)
    hard = "（无）"
    tender = "（无）"
    boq = ""
    req_block = ""
    # 已确认工程类别优先；未确认才关键词推断
    project_role = role_from_project_biz(biz.biz_type, biz.biz_subtype) or "其他"
    overview: dict = {}
    if row is not None:
        overview_raw = _loads(row.overview_json, {})
        overview = overview_raw if isinstance(overview_raw, dict) else {}
        title = None
        summary = None
        if overview:
            raw_title = overview.get("title") or overview.get("name")
            title = str(raw_title).strip() if raw_title else None
            summary = str(overview.get("summary") or "") or None
            req_block = format_requirements_for_prompt(
                overview.get("procurement_scope")
                if isinstance(overview.get("procurement_scope"), dict)
                else None,
                purpose="directions",
                limit=36,
                max_chars=2200,
            )
        md_excerpt, md_full = _read_md_excerpt(row, md_limit=1800)
        from app.domains.parse.evidence_pack import collect_evidence_regions

        regions = collect_evidence_regions(md_full or md_excerpt or "")
        if project_role == "其他":
            from app.domains.plan.chapter_context import infer_project_role

            project = db.get(Project, project_id)
            role_title = (project.title if project else None) or title or ""
            project_role = infer_project_role(
                project_title=role_title,
                overview=overview,
                md_excerpt=md_excerpt or "",
                evidence_regions=regions,
            )
        boq_excerpt = str(row.boq_text)[:2500] if getattr(row, "boq_text", None) else None
        facts = extract_hard_facts(
            title=title,
            summary=summary,
            md_excerpt=md_full or md_excerpt,
            boq_excerpt=boq_excerpt,
        )
        hard = format_hard_facts_block(facts)
        tender = md_excerpt or "（无）"
        if boq_excerpt:
            boq = "工程量清单摘录：\n" + boq_excerpt[:1200]

    chapter_lines = []
    for cid, title in chapters:
        pack = build_chapter_context_pack(
            db,
            project_id,
            chapter_title=title,
            plan_text=plan_text or "",
            chapter_key=cid,
            biz_type=biz.biz_type,
            biz_subtype=biz.biz_subtype,
            biz_detail=biz.biz_detail,
        )
        compact = format_chapter_context_compact(pack)
        if compact:
            chapter_lines.append(
                f"- chapter_key={cid}｜{title}\n  {compact.replace(chr(10), chr(10) + '  ')}"
            )
        else:
            chapter_lines.append(f"- chapter_key={cid}｜{title}")
    chapters_payload = "\n".join(chapter_lines)

    named, truncated = assemble_named_blocks(
        [
            ("hard_facts", hard, 1),
            ("requirements", req_block, 2),
            ("boq", boq, 3),
            ("tender", tender, 4),
        ],
        budget=DIRECTIONS_CONTEXT_BUDGET - 2000,
    )
    relevant = "\n\n".join(
        x
        for x in (
            named.get("hard_facts"),
            ("采购需求/服务内容：\n" + named["requirements"]) if named.get("requirements") else "",
            named.get("boq"),
            named.get("tender"),
        )
        if x
    )
    # 全局仅保留角色元信息；章级规划节已写入 chapters_payload
    plan_excerpt = f"项目角色：{project_role}" if project_role else "（章级规划节见各章上下文）"
    return DirectionsPromptInputs(
        chapters_payload=chapters_payload,
        plan_excerpt=plan_excerpt,
        relevant_context=relevant or "（无）",
        biz=biz,
        context_truncated=truncated,
        expected=list(chapters),
    )


def build_outline_prompt_inputs(
    db: Session,
    project_id: str,
    *,
    plan_text: str,
    directions_block: str | None,
    catalog_chapters: list[str] | None = None,
    chapter_title: str | None = None,
    chapter_key: str | None = None,
    l1_direction_md: str = "",
    direction_chapters: list[tuple[str, str, str]] | None = None,
) -> OutlinePromptInputs:
    """装配目录 Prompt 输入。

    单章/分批：经 ChapterQuery 装配；整树：对各方向章组装 compact，禁止仅全局 plan 文首。
    direction_chapters=[(chapter_key, title, content_md), ...]。
    """
    from app.domains.plan.chapter_context import (
        ChapterQuery,
        assemble_chapter_context,
        format_chapter_context_compact,
    )
    from app.domains.plan.context import load_catalog_basis

    biz = load_project_biz(db, project_id)
    basis_mode, catalog = load_catalog_basis(db, project_id)
    catalog_block = format_catalog_block(basis_mode, catalog)
    row = db.get(ParseResult, project_id)
    scores: Any = []
    hard = "（无）"
    req_block = ""
    chapter_pack_text = ""
    plan_for_prompt = (plan_text or "")[:2500]
    if row is not None:
        scores = _loads(row.scores_json, [])
        overview = _loads(row.overview_json, {})
        title = None
        summary = None
        if isinstance(overview, dict):
            raw_title = overview.get("title") or overview.get("name")
            title = str(raw_title).strip() if raw_title else None
            summary = str(overview.get("summary") or "") or None
            req_block = format_requirements_for_prompt(
                overview.get("procurement_scope")
                if isinstance(overview.get("procurement_scope"), dict)
                else None,
                purpose="outline",
                limit=36,
                # 树生成：仅条目标题短清单，管理章靠它实例化风险/关键点
                max_chars=1000,
            )
        md_excerpt, md_full = _read_md_excerpt(row, md_limit=1800)
        facts = extract_hard_facts(
            title=title,
            summary=summary,
            md_excerpt=md_full or md_excerpt,
        )
        hard = format_hard_facts_block(facts)

    if chapter_title and str(chapter_title).strip():
        pack = assemble_chapter_context(
            db,
            ChapterQuery(
                project_id=project_id,
                chapter_key=(chapter_key or "").strip() or None,
                title=str(chapter_title).strip(),
                l1_direction_md=l1_direction_md or "",
                biz_type=biz.biz_type,
                biz_subtype=biz.biz_subtype,
                biz_detail=biz.biz_detail,
            ),
            plan_text=plan_text or "",
        )
        chapter_pack_text = format_chapter_context_compact(pack)
        # 单章：规划节优先；无匹配则留空元信息，不回退全文头 2000
        plan_section = str(pack.get("plan_section") or "").strip()
        plan_for_prompt = plan_section or (
            f"项目角色：{pack.get('project_role') or '其他'}｜"
            f"对象：{pack.get('work_object') or '其他'}"
        )
        pack_hard = str(pack.get("hard_facts") or "").strip()
        pack_req = str(pack.get("requirements") or "").strip()
        pack_score = str(pack.get("score_details") or "").strip()
        bits = [x for x in (chapter_pack_text, pack_hard, pack_req, pack_score) if x]
        if bits:
            hard = "\n\n".join(bits)
    elif direction_chapters:
        # 整树：按方向章经 ChapterQuery 汇总，禁止仅 plan 文首
        bits: list[str] = []
        for ck, ct, cmd in direction_chapters[:12]:
            if not (ct or "").strip():
                continue
            pack = assemble_chapter_context(
                db,
                ChapterQuery(
                    project_id=project_id,
                    chapter_key=(ck or "").strip() or None,
                    title=str(ct).strip(),
                    l1_direction_md=(cmd or "")[:2200],
                    biz_type=biz.biz_type,
                    biz_subtype=biz.biz_subtype,
                    biz_detail=biz.biz_detail,
                ),
                plan_text=plan_text or "",
            )
            compact = format_chapter_context_compact(pack)
            if compact:
                bits.append(f"【{ct}】\n{compact}")
        if bits:
            joined = "\n\n".join(bits)
            plan_for_prompt = joined[:2500]
            hard = joined[:3200]

    score_index = format_score_short_index(scores, limit=500) or "（无）"
    allowlist = {str(x["id"]) for x in normalize_score_items(scores)}
    chapters = [c for c in (catalog_chapters or catalog or []) if str(c).strip()]
    chapter_count = len(chapters) if chapters else max(1, len(catalog) or 8)

    named, truncated = assemble_named_blocks(
        [
            ("catalog_basis", catalog_block, 1),
            ("directions", directions_block or "（无）", 2),
            # 分批/单章也保留采购短清单；章包匹配细则另在 hard_facts 中叠加
            ("requirements", req_block, 3),
            ("score_catalog", score_index, 4),
            ("plan_excerpt", plan_for_prompt, 5),
            ("hard_facts", hard, 6),
        ],
        budget=OUTLINE_CONTEXT_BUDGET,
    )
    req_named = named.get("requirements") or ""
    hard_named = named.get("hard_facts") or hard
    if req_named:
        hard_named = ("采购需求/服务内容：\n" + req_named + "\n\n" + hard_named).strip()
    return OutlinePromptInputs(
        catalog_basis=named.get("catalog_basis") or catalog_block,
        directions=named.get("directions") or "（无）",
        plan_excerpt=named.get("plan_excerpt") or "（无）",
        score_catalog=named.get("score_catalog") or score_index,
        hard_facts=hard_named,
        basis_mode=basis_mode,
        catalog_lines=catalog,
        chapter_count=chapter_count,
        score_allowlist=allowlist,
        biz=biz,
        context_truncated=truncated,
    )
