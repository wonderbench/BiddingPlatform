"""规划上下文：规划提示词与解析上下文装配。"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import format_scores_for_prompt, normalize_score_items
from app.domains.plan.context.catalog_facts import (
    _loads,
    extract_hard_facts,
    format_catalog_block,
    format_hard_facts_block,
    resolve_catalog_basis,
)
from app.domains.projects.models import Project


def plan_system_prompt() -> str:
    """规划生成系统提示：公共基础（不含单行业专属正文）；Profile 由 renderer 注入。"""
    from app.integrations.llm.prompts import get_prompt
    from app.integrations.llm.prompts.base import fill_common_system_guard

    spec = get_prompt("plan.generate")
    guard = fill_common_system_guard(industry_profile="（未指定工程类别）")
    return (
        spec.system_template.replace("{{common_system_guard}}", guard)
        .replace("{{target_chars_min}}", "2500")
        .replace("{{target_chars_max}}", "4500")
    )


def plan_user_prompt(context: str) -> str:
    return (
        "请根据下列招文信息生成「项目规划方案」Markdown。\n"
        "要求：开篇落实硬指标；章节结构跟随本项目的目录依据或评分要点，"
        "勿套用与上下文无关的行业模板。\n\n"
        f"{context}"
    )


def build_parse_context(
    db: Session,
    project_id: str,
    *,
    md_limit: int = 6000,
    score_limit: int = 30,
    with_score_ids: bool = True,
    purpose: str = "default",
) -> str:
    """拼装解析上下文。

    purpose=plan 时压缩摘录与评分细则，降低规划流式首包等待（仍保留硬指标与评分骨架）。
    purpose=directions 时注入精简清单摘录，支撑分点编写方向（控长以换速度）。
    """
    # 规划生成：优先短上下文 → 更快 TTFT；硬指标仍从全量摘录抽取
    # 编写方向：保留清单但控长，避免单章/批量方向被超长 prompt 拖慢
    score_detail_limit = 400
    summary_limit = 0  # 0=不截
    boq_inject_limit = 0
    if purpose == "plan":
        md_limit = min(md_limit, 2000)
        # 全量评分骨架进 prompt；细则截断控长
        score_limit = max(score_limit, 500)
        score_detail_limit = 80
        summary_limit = 1600
    elif purpose == "directions":
        md_limit = min(md_limit, 1800)
        score_limit = max(score_limit, 500)
        score_detail_limit = 80
        summary_limit = 1000
        boq_inject_limit = 1200
    elif purpose == "outline":
        md_limit = min(md_limit, 1800)
        score_limit = max(score_limit, 500)
        score_detail_limit = 80
        summary_limit = 1200
    elif purpose == "chapter":
        # 章撰写：压缩概况与评分细则，优先保留硬指标/需求/招文摘录
        md_limit = min(md_limit, 3000)
        score_limit = max(score_limit, 500)
        score_detail_limit = 80
        summary_limit = 600

    row = db.get(ParseResult, project_id)
    if row is None:
        return "（暂无解析结果，请结合项目名称自行拟定结构。）"

    project = db.get(Project, project_id)
    overview = _loads(row.overview_json, {})
    parts: list[str] = []
    mode = "score"
    catalog: list[str] = []
    title: str | None = None
    summary: str | None = None
    lot_label: str | None = None
    lot_budget: str | None = None
    md_excerpt: str | None = None
    md_full_for_facts: str | None = None

    if isinstance(overview, dict):
        raw_title = overview.get("title") or overview.get("name")
        title = str(raw_title).strip() if raw_title else None
        raw_summary = overview.get("summary") or overview.get("desc")
        summary = str(raw_summary) if raw_summary else None
        if title:
            parts.append(f"项目名称：{title}")
        # 用户确认的工程类别优先；否则用解析启发式
        biz = (project.biz_type if project and project.biz_type else None) or overview.get(
            "biz_type"
        )
        if biz and str(biz).strip():
            parts.append(f"工程类别：{str(biz).strip()}")
            # 行业侧重点改由 IndustryProfile 注入 system；此处不再写分类提示
        if summary:
            shown = summary
            if summary_limit and len(shown) > summary_limit:
                shown = shown[:summary_limit] + "\n…（概况已截断）"
            parts.append(f"概况：{shown}")
        # 多标段：写入已选标段，便于规划/目录贴合片区
        lots = overview.get("lots") if isinstance(overview.get("lots"), list) else []
        sel = overview.get("selected_lot_id")
        if sel and lots:
            hit = next((x for x in lots if isinstance(x, dict) and x.get("id") == sel), None)
            if hit:
                name = hit.get("name") or sel
                att = hit.get("attachment") or ""
                lot_label = str(name) + (f"（{att}）" if att else "")
                parts.append(f"写作标段：{lot_label}")
                if hit.get("budget") is not None and str(hit.get("budget")).strip():
                    lot_budget = str(hit.get("budget")).strip()
                    parts.append(f"标段预算金额：{lot_budget} 元")
        mode, catalog = resolve_catalog_basis(overview)
        parts.append(format_catalog_block(mode, catalog))
    elif overview:
        parts.append(str(overview))

    if row.markdown_path:
        files_root = Path(get_settings().FILES_ROOT)
        md_path = files_root / row.markdown_path
        if md_path.is_file():
            text = md_path.read_text(encoding="utf-8", errors="replace")
            # 硬指标可用稍长窗；注入 prompt 的摘录用 md_limit
            md_full_for_facts = text[:8000]
            md_excerpt = text[:md_limit]
            if len(text) > md_limit:
                md_excerpt += "\n…（后文已截断）"

    boq_excerpt = None
    mileage_parts: list[str] = []
    if summary:
        mileage_parts.append(summary)
    if md_full_for_facts or md_excerpt:
        mileage_parts.append(md_full_for_facts or md_excerpt or "")
    if getattr(row, "boq_text", None):
        boq_cap = 2500 if purpose == "directions" else 6000
        boq_excerpt = str(row.boq_text)[:boq_cap]
        mileage_parts.append(str(row.boq_text))
    # 清单 JSON 很大：仅在尚未抽出里程时再扫，避免无谓拼接
    need_boq_items_scan = not any(
        re.search(r"([\d.]+)\s*(?:km|公里)", p or "", flags=re.I) for p in mileage_parts
    )
    if need_boq_items_scan and getattr(row, "boq_items_json", None):
        if not boq_excerpt:
            boq_cap = 2500 if purpose == "directions" else 6000
            boq_excerpt = str(row.boq_items_json)[:boq_cap]
        # 规划路径只扫含数字+公里的片段，避免整表进 prompt（不进 parts，仅 mileage）
        items_raw = str(row.boq_items_json)
        if purpose in ("plan", "directions", "outline") and len(items_raw) > 24_000:
            # 抽含 km/公里 的邻域切片
            slices: list[str] = []
            for m in re.finditer(r".{0,80}[\d.]+\s*(?:km|公里).{0,40}", items_raw, flags=re.I):
                slices.append(m.group(0))
                if len(slices) >= 12:
                    break
            mileage_parts.append("\n".join(slices) if slices else items_raw[:8000])
        else:
            mileage_parts.append(items_raw)

    facts = extract_hard_facts(
        title=title,
        summary=summary,
        md_excerpt=md_full_for_facts or md_excerpt,
        lot_label=lot_label,
        lot_budget=lot_budget,
        boq_excerpt=boq_excerpt,
        mileage_scan="\n".join(mileage_parts) if mileage_parts else None,
    )
    # 硬指标紧挨概况之后，便于模型优先落地
    parts.insert(
        min(2, len(parts)),
        format_hard_facts_block(facts, purpose=purpose),
    )
    from app.domains.projects.facts_service import format_confirmed_facts_block

    confirmed_block = format_confirmed_facts_block(db, project_id)
    if confirmed_block:
        parts.insert(min(2, len(parts)), confirmed_block)

    # Step2–4 统一消费采购需求全集（按 purpose 加权，不按 kind 删除）
    if purpose in ("plan", "outline", "directions", "chapter") and isinstance(overview, dict):
        from app.domains.parse.procurement_scope import format_requirements_for_prompt

        req_purpose = purpose if purpose in ("plan", "outline", "directions", "chapter") else "default"
        req_block = format_requirements_for_prompt(
            overview.get("procurement_scope")
            if isinstance(overview.get("procurement_scope"), dict)
            else None,
            purpose=req_purpose,  # type: ignore[arg-type]
            limit=36 if purpose != "chapter" else 24,
            max_chars=2800 if purpose == "plan" else 2200,
        )
        if req_block:
            parts.insert(
                min(3, len(parts)),
                "采购需求/服务内容：\n" + req_block,
            )

    # 章撰写：招文摘录置于评分块之前，避免 handler 截断时挤掉摘录
    if purpose == "chapter" and md_excerpt:
        from app.integrations.llm.prompts.fence import fence_untrusted

        parts.append("招文摘录：\n" + fence_untrusted(md_excerpt, name="tender_excerpt"))
        md_excerpt = None

    scores = _loads(row.scores_json, [])
    if purpose in ("plan", "outline", "directions", "chapter"):
        from app.domains.plan.context_budget import (
            format_priority_score_details,
            format_score_short_index,
        )

        score_block = format_score_short_index(
            scores, limit=score_limit, with_ids=with_score_ids
        )
        if score_block:
            parts.append("评分要点短索引：\n" + score_block)
        elif normalize_score_items(scores):
            parts.append("评分要点：（已录入但格式异常，请重新保存评分项）")
        if purpose == "plan":
            priority = format_priority_score_details(
                scores, limit=12, detail_limit=score_detail_limit
            )
            if priority:
                parts.append("高优先级评分细则：\n" + priority)
            # 否决条款短索引（独立数据集，规划需可见）
            veto_raw = _loads(row.veto_json, [])
            veto_items = normalize_score_items(veto_raw)
            if veto_items:
                veto_lines = []
                for i, v in enumerate(veto_items[:12], start=1):
                    name = str(v.get("name") or "").strip()
                    if name:
                        veto_lines.append(f"{i}. {name[:120]}")
                if veto_lines:
                    parts.append("否决/废标条款：\n" + "\n".join(veto_lines))
        elif purpose == "chapter":
            priority = format_priority_score_details(
                scores, limit=8, detail_limit=score_detail_limit
            )
            if priority:
                parts.append("高优先级评分细则：\n" + priority)
    else:
        score_block = format_scores_for_prompt(
            scores,
            limit=score_limit,
            with_ids=with_score_ids,
            detail_limit=score_detail_limit,
        )
        if score_block:
            parts.append("评分要点：\n" + score_block)
        elif normalize_score_items(scores):
            parts.append("评分要点：（已录入但格式异常，请重新保存评分项）")

    # 编写方向需要清单工序细节；规划路径仅用清单抽硬指标，不整段注入
    if purpose == "directions" and boq_excerpt:
        inject = boq_excerpt[: boq_inject_limit or 1600]
        parts.append("工程量清单摘录：\n" + inject)

    if md_excerpt:
        from app.integrations.llm.prompts.fence import fence_untrusted

        parts.append("招文摘录：\n" + fence_untrusted(md_excerpt, name="tender_excerpt"))

    return "\n\n".join(parts) if parts else "（解析内容为空，请结合项目自行拟定。）"
