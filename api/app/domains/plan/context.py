"""从解析结果拼装 LLM 上下文片段。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import format_scores_for_prompt, normalize_score_items
from app.domains.projects.models import Project

# 与提取页 basis_mode 对齐
_BASIS_LABELS = {
    "score": "按技术评分项",
    "tech_dir": "按技术标目录要求",
    "existing": "按已有目录生成",
    "part": "按分部分项",
}


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def format_structured_parse_blocks(
    overview: dict[str, Any] | None,
    scores: Any = None,
    veto: Any = None,
    *,
    purpose: str = "plan",
) -> dict[str, str]:
    """从概况/评分/否决抽出短文本块：requirements / scores / veto。"""
    from app.domains.parse.procurement_scope import format_requirements_for_prompt
    from app.domains.plan.context_budget import format_score_short_index

    out: dict[str, str] = {}
    scope = None
    if isinstance(overview, dict) and isinstance(overview.get("procurement_scope"), dict):
        scope = overview["procurement_scope"]
    req_purpose = purpose if purpose in ("plan", "outline", "directions", "chapter") else "default"
    req = format_requirements_for_prompt(
        scope,
        purpose=req_purpose,  # type: ignore[arg-type]
        limit=36 if purpose != "chapter" else 24,
        max_chars=2800 if purpose == "plan" else 2200,
    )
    if req:
        out["requirements"] = req

    score_block = format_score_short_index(scores, limit=500)
    if score_block:
        out["scores"] = score_block

    veto_items = normalize_score_items(veto)
    if veto_items:
        lines: list[str] = []
        for i, v in enumerate(veto_items[:12], start=1):
            name = str(v.get("name") or "").strip()
            if name:
                lines.append(f"{i}. {name[:120]}")
        if lines:
            out["veto"] = "\n".join(lines)
    return out


def _as_str_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [ln.rstrip() for ln in raw.splitlines() if ln.strip()]
    return []


def _biz_category_hint(biz: str) -> str | None:
    """按已确认工程类别给出侧重点（仅注入用户上下文，不进系统 Prompt）。"""
    b = biz.strip()
    if not b:
        return None
    if re.search(r"养护|巡检|保洁", b):
        return "类别侧重提示：巡检养护工序与频次、分区责任与应急响应。"
    if re.search(r"监理|检测|监测", b):
        return "类别侧重提示：旁站巡视、平行检测与资料闭环。"
    if re.search(r"市政|新建|道路工程|施工", b):
        return "类别侧重提示：施工组织、质量安全与验收节点。"
    return f"类别侧重提示：按「{b}」组织实施路径、人员与验收，勿套用无关类别模板。"


def resolve_catalog_basis(overview: dict[str, Any] | None) -> tuple[str, list[str]]:
    """从 overview 解析目录依据模式与章节列表。

    返回 (basis_mode, catalog_lines)。score 模式 catalog 可为空（由评分项驱动）。
    """
    ov = overview if isinstance(overview, dict) else {}
    mode = ov.get("basis_mode") or "score"
    if mode not in _BASIS_LABELS:
        mode = "score"

    lines: list[str] = []
    if mode == "tech_dir":
        lines = _as_str_list(ov.get("tech_dir"))
    elif mode == "existing":
        lines = _as_str_list(ov.get("existing_toc"))
        if not lines:
            lines = _as_str_list(ov.get("existing_toc_text"))
    elif mode == "part":
        raw = ov.get("part_basis_text")
        lines = [
            ln.rstrip()
            for ln in str(raw or "").splitlines()
            if ln.strip() and not ln.strip().startswith("依据工程量清单")
        ]
    # 非 score 且空：回退到已写入的 toc/sections（保存时通常已是依据内容）
    if mode != "score" and not lines:
        lines = _as_str_list(ov.get("toc")) or _as_str_list(ov.get("sections"))

    return mode, lines[:80]


def catalog_basis_label(mode: str) -> str:
    return _BASIS_LABELS.get(mode, mode)


def load_catalog_basis(db: Session, project_id: str) -> tuple[str, list[str]]:
    """从 parse_results.overview_json 读取目录依据。"""
    row = db.get(ParseResult, project_id)
    if row is None:
        return "score", []
    overview = _loads(row.overview_json, {})
    if not isinstance(overview, dict):
        return "score", []
    return resolve_catalog_basis(overview)


def format_catalog_block(mode: str, lines: list[str]) -> str:
    label = _BASIS_LABELS.get(mode, mode)
    if mode == "score":
        return f"目录依据模式：{label}（以评分要点为骨架）"
    if not lines:
        return f"目录依据模式：{label}\n目录依据：（空，请结合评分与招文自拟）"
    body = "\n".join(f"- {x}" for x in lines)
    return f"目录依据模式：{label}\n目录依据（须优先对齐）：\n{body}"


def extract_hard_facts(
    *,
    title: str | None = None,
    summary: str | None = None,
    md_excerpt: str | None = None,
    lot_label: str | None = None,
    lot_budget: str | None = None,
    boq_excerpt: str | None = None,
    mileage_scan: str | None = None,
) -> list[str]:
    """从概况/招文/标段/清单抽取须写入规划正文的硬指标（规则抽取，不调 LLM）。"""
    blob = "\n".join(
        x
        for x in (
            title or "",
            summary or "",
            (md_excerpt or "")[:8000],
            (boq_excerpt or "")[:6000],
        )
        if x
    )
    facts: list[str] = []
    seen: set[str] = set()

    def add(label: str, value: str) -> None:
        value = re.sub(r"\s+", " ", value).strip(" 。；;，,")
        if not value or len(value) > 120:
            return
        key = f"{label}:{value}"
        if key in seen:
            return
        seen.add(key)
        facts.append(f"{label}：{value}")

    if title and str(title).strip():
        add("项目名称", str(title).strip())
    if lot_label:
        add("写作标段", lot_label)
    if lot_budget and str(lot_budget).strip():
        budget = str(lot_budget).strip().replace(",", "").replace("，", "")
        add("标段预算金额", f"{budget} 元")

    # 概况中「1. 项目名称：…」类条目优先保留
    for m in re.finditer(
        r"(?:^|\n)\s*\d+[\.、]\s*((?:项目名称|采购编号|项目编号|招标编号|采购单位|"
        r"项目地点|服务期限|项目内容|预算金额|预算)[^\n]{2,100})",
        summary or "",
    ):
        line = m.group(1).strip()
        if "：" in line:
            if line not in seen:
                seen.add(line)
                facts.append(line)
        elif ":" in line:
            normalized = line.replace(":", "：", 1)
            if normalized not in seen:
                seen.add(normalized)
                facts.append(normalized)

    for m in re.finditer(
        r"(?:采购编号|项目编号|招标编号)[：:\s]*([A-Za-z0-9][A-Za-z0-9\-–—]{5,})",
        blob,
    ):
        add("项目编号", m.group(1))

    # 金额：预算/限价/人民币 + 数字
    for m in re.finditer(
        r"(?:预算金额|合同估算价|最高限价|预算|人民币)\s*[：:]?\s*"
        r"(?:人民币\s*)?([\d,，]+\.?\d*)\s*元",
        blob,
    ):
        add("金额", m.group(0)[:80].replace("，", ","))
    for m in re.finditer(r"人民币\s*([\d,，]+\.\d{2})\s*元?", blob):
        add("金额", f"人民币 {m.group(1).replace('，', ',')} 元")

    # 养护里程：可对清单全文扫描；排除方圆/运距；优先巡视/养护语境
    mile_blob = mileage_scan or blob
    mileage_cands: list[tuple[float, float, str]] = []
    for m in re.finditer(r"([\d.]+)\s*(?:km|公里)", mile_blob, flags=re.IGNORECASE):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        if val <= 0 or val > 10_000:
            continue
        left = mile_blob[max(0, m.start() - 20) : m.start()]
        if re.search(r"方圆|半径|运距|运输", left):
            continue
        ctx = mile_blob[max(0, m.start() - 48) : m.end() + 16]
        score = 0.0
        if re.search(r"养护|巡视|里程|服务范围|市政设施|道路|片区", ctx):
            score += 12.0
        if re.search(r"约", ctx):
            score += 2.0
        score += min(val, 500) / 100.0
        mileage_cands.append((score, val, f"{m.group(1)}km"))
    if mileage_cands:
        mileage_cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
        add("服务范围里程", mileage_cands[0][2])

    for m in re.finditer(
        r"((?:CJJ|GB/T|GB|JTG|JTJ)\s*[\dA-Za-z\-–—]+)",
        blob,
    ):
        add("技术规范", re.sub(r"\s+", "", m.group(1)))

    deduped: list[str] = []
    seen_line: set[str] = set()
    for f in facts:
        if f in seen_line:
            continue
        seen_line.add(f)
        deduped.append(f)
    return deduped[:28]


def format_hard_facts_block(facts: list[str], *, purpose: str = "default") -> str:
    if not facts:
        return (
            "硬指标摘录：（未能自动抽出编号/金额/规模等；"
            "请仅使用下文概况与招文中确有的事实，缺项写「招文未载明」。）"
        )
    body = "\n".join(f"- {x}" for x in facts)
    # 章撰写不强制「开篇项目总体认知」口吻，避免误导单章正文
    if purpose == "chapter":
        return (
            "硬指标摘录（有则照录量化与编号类事实，无则写「招文未载明」，禁止编造）：\n"
            + body
        )
    return (
        "硬指标摘录（须写入开篇「项目总体认知与响应」，禁止空话替代；"
        "有则照录量化与编号类事实，无则写「招文未载明」，禁止编造）：\n" + body
    )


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


def outline_system_prompt(basis_mode: str, *, max_level: int = 5) -> str:
    """目录生成系统提示：统一走 Prompt registry（outline.generate 实发文案）。"""
    from app.integrations.llm.prompts.outline import build_outline_system

    return build_outline_system(basis_mode, max_level=max_level)


def directions_system_prompt() -> str:
    """批量章编写方向：委托 registry CURRENT（未注入行业时的公共底稿）。"""
    from app.integrations.llm.prompts import get_prompt
    from app.integrations.llm.prompts.base import fill_common_system_guard

    spec = get_prompt("outline.directions")
    guard = fill_common_system_guard(industry_profile="（未指定工程类别）")
    return (
        spec.system_template.replace("{{common_system_guard}}", guard)
        .replace("{{direction_chars_min}}", "500")
        .replace("{{direction_chars_max}}", "800")
    )


def directions_user_prompt(
    chapters: list[str],
    plan_excerpt: str,
    parse_ctx: str,
) -> str:
    """兼容旧测试的章名列表装配；生产路径走 render_outline_directions。"""
    chapter_lines = "\n".join(
        f"- id=ch{i + 1}｜{t}" for i, t in enumerate(chapters)
    )
    plan = (plan_excerpt or "（尚无写作规划）")[:2000]
    return (
        "请为以下章节生成编写方向。\n\n"
        f"章节、ID及相关评分点：\n{chapter_lines}\n\n"
        f"相关规划摘录：\n{plan}\n\n"
        f"项目硬事实与本批相关招文：\n{parse_ctx}\n\n"
        "<USER_REQUIREMENTS>\n（无）\n</USER_REQUIREMENTS>"
    )


def direction_one_system_prompt() -> str:
    return (
        "你是投标技术标撰写顾问。仅输出 JSON 对象，不要 Markdown 说明。"
        "字段：content（字符串，该章编写方向，约 500-800 个汉字；"
        "关键点/风险/总体方案/重点难点类可达 900-1400）。"
        "必须严格换行：「1.」「2.」主题块（通常 3–5 块，了解/认知类优先覆盖六维）"
        "与另起行的「(1)」「(2)」要点（每块至少 2 条）；"
        "禁止同行堆编号、禁止一段摘要；须引用招文具体指标。"
    )


def direction_one_user_prompt(
    chapter_title: str,
    plan_excerpt: str,
    parse_ctx: str,
    current_content: str | None = None,
    extra_require: str | None = None,
) -> str:
    plan = (plan_excerpt or "（尚无写作规划）")[:2000]
    prior = (current_content or "").strip()
    extra = (extra_require or "").strip()
    from app.integrations.llm.prompts.outline import direction_char_budget

    d_min, d_max = direction_char_budget(chapter_title)
    parts = [
        f"请为「{chapter_title}」重写一章编写方向。\n"
        f"输出 JSON：{{\"content\":\"…\"}}，content 约 {d_min}-{d_max} 汉字。\n"
        "强制格式（真实换行）：\n"
        "1. 主题块\n"
        "(1) 要点……\n"
        "(2) 要点……\n"
        "2. 主题块\n"
        "(1) ……\n"
        "(2) ……\n"
        "若章名侧重了解/认知/响应，优先六维："
        "概况与需求、作业内容、清单工序、资源配置、现场环境、管理机制"
        "（通常 3–5 块；每维至少 2 条 (1)(2)；不相关可省略）。\n"
        "禁止把多个 1. 2. 或 (1)(2) 写在同一行。\n\n",
        f"写作规划摘录：\n{plan}\n\n",
        f"招文信息：\n{parse_ctx}\n",
    ]
    if prior:
        # 仅保留风格参考，避免长旧文拖慢重写
        parts.append(f"\n当前编写方向（可参考结构，勿照抄拉长）：\n{prior[:700]}\n")
    if extra:
        parts.append(f"\n补充要求：\n{extra}\n")
    return "".join(parts)


def chapter_preview_system_prompt(max_level: int = 4) -> str:
    level = max(3, min(7, max_level))
    return (
        "你是投标技术标目录策划。仅输出 JSON 数组，不要 Markdown 说明。"
        "每项字段：title（字符串）、level（整数，从 1 起；1 为本章标题或一级节）。"
        "数组仅包含本章目录节点，按先序排列；可用扁平列表带 level，"
        f"勿输出其他章；展开深度约 {level} 级（level 最大值宜达到 {level}）。"
        "一级节标题宜带「一、」「二、」等序号风格（与章内相对，不含全书章号）。"
        "标题宜短；总节点宜精炼，避免同义重复。"
    )


def chapter_preview_user_prompt(
    chapter_title: str,
    direction_content: str,
    plan_excerpt: str,
    parse_ctx: str,
    *,
    catalog_style: str | None = None,
    catalog_level: int | None = None,
    extra_require: str | None = None,
) -> str:
    style = _normalize_catalog_style(catalog_style)
    hint = _CATALOG_STYLE_HINTS.get(style, _CATALOG_STYLE_HINTS["通用"])
    level = catalog_level if catalog_level is not None else 4
    level = max(3, min(7, level))
    plan = (plan_excerpt or "（尚无写作规划）")[:1800]
    direction = (direction_content or "（待补充）")[:2200]
    extra = (extra_require or "").strip()
    body = (
        f"请生成本章「{chapter_title}」的目录预览 JSON 数组。\n"
        f"目录风格：{style}——{hint}\n"
        f"目标层级：约 {level} 级（节点 level 覆盖到该深度）。\n\n"
        f"本章编写方向：\n{direction}\n\n"
        f"写作规划摘录：\n{plan}\n\n"
        f"招文信息：\n{parse_ctx}\n"
    )
    if extra:
        body += f"\n补充要求：\n{extra}\n"
    return body


def format_directions_block(items: list[tuple[str, str, str]] | list[tuple[str, str]]) -> str:
    """将章级编写方向格式化为目录生成 prompt 前缀。

    优先三元组 (chapter_key, title, content)；兼容历史二元组 (title, content)。
    单章过长时截断，避免目录 Job 上下文爆炸；保留编号结构头部即可。
    """
    if not items:
        return ""
    lines = []
    for idx, row in enumerate(items):
        if len(row) >= 3:
            chapter_key, title, content = row[0], row[1], row[2]
        else:
            chapter_key, title, content = "", row[0], row[1]
        body = (content or "").strip() or "（待补充）"
        if len(body) > 900:
            body = body[:900] + "…"
        key_part = f"chapter_key={chapter_key}｜" if (chapter_key or "").strip() else ""
        lines.append(f"{idx + 1}. {key_part}{title}：\n{body}")
    return "编写方向摘要：\n" + "\n\n".join(lines) + "\n\n"


def outline_user_prompt(
    *,
    plan_text: str,
    parse_ctx: str,
    basis_mode: str,
    catalog_style: str | None = None,
    catalog_level: int | None = None,
    chapter_depths: dict[str, int] | None = None,
    catalog_chapters: list[str] | None = None,
    directions_block: str | None = None,
) -> str:
    level = catalog_level if catalog_level is not None else 4
    level = max(3, min(6, level))
    chapter_n = 0
    if catalog_chapters:
        chapter_n = len([c for c in catalog_chapters if isinstance(c, str) and c.strip()])
    # 按章充分展开：章数×8 为下限暗示，避免旧版 8–25 总节点压扁树
    min_nodes = max(40, chapter_n * 8) if chapter_n else 40
    if basis_mode == "score":
        trail = (
            f"请生成技术标目录 JSON 数组：一级节点须与各评分章/编写方向一一对应并展开到约 {level} 级；"
            f"总节点数宜不少于 {min_nodes}，勿压成扁平短列表；"
            "招文中的评分要点已带 [id]，请在 score_refs 中引用。"
        )
    else:
        trail = (
            f"请生成技术标目录 JSON 数组：一级节点须覆盖「目录依据」主要条目并展开到约 {level} 级；"
            f"总节点数宜不少于 {min_nodes}，勿压成扁平短列表；"
            "评分 [id] 能映射则写入 score_refs。"
        )
    prefs = _format_catalog_prefs(
        catalog_style=catalog_style,
        catalog_level=catalog_level,
        chapter_depths=chapter_depths,
        catalog_chapters=catalog_chapters,
        plan_text=plan_text,
    )
    head = directions_block or ""
    return (
        f"{head}{prefs}写作规划：\n{plan_text[:2500]}\n\n招文信息：\n{parse_ctx}\n\n{trail}"
    )


# 目录风格短约束（与前端卡片文案对齐；无 VIP 档）
_CATALOG_STYLE_HINTS: dict[str, str] = {
    "通用": "均衡规范的通用结构，章节覆盖完整、层级清楚。",
    "简洁": "精简表达、突出重点，避免同义堆叠与过细拆分。",
    "专业": "多用行业术语与规范表述，体现专业深度。",
    "拆解": "优势导向、竞争性强，关键得分点拆细并前置响应。",
    "承诺": "结构严谨、措施可核验，承诺类表述具体可落地。",
}


def extract_plan_chapter_titles(md: str) -> list[str]:
    """规划稿回退：优先二级标题；跳过文档大标题式 H1。"""
    level1: list[str] = []
    level2: list[str] = []
    for raw in (md or "").splitlines():
        line = raw.strip()
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if not m:
            continue
        title = re.sub(r"\s+#+\s*$", "", m.group(2)).strip()
        if not title:
            continue
        depth = len(m.group(1))
        if depth == 1:
            level1.append(title)
        elif depth == 2:
            level2.append(title)
    if level2:
        return level2
    return [t for t in level1 if not _looks_like_plan_doc_title(t)]


def _looks_like_plan_doc_title(title: str) -> bool:
    t = title.strip()
    if not t:
        return True
    return ("规划方案" in t or "项目规划" in t) and len(t) >= 16


def _normalize_catalog_style(style: str | None) -> str:
    text = (style or "通用").strip()
    if text.endswith("型") and len(text) > 1:
        text = text[:-1]
    return text or "通用"


def _format_catalog_prefs(
    *,
    catalog_style: str | None,
    catalog_level: int | None,
    chapter_depths: dict[str, int] | None,
    catalog_chapters: list[str] | None,
    plan_text: str,
) -> str:
    if not catalog_style and catalog_level is None and not chapter_depths:
        return ""
    style = _normalize_catalog_style(catalog_style)
    level = catalog_level if catalog_level is not None else 3
    hint = _CATALOG_STYLE_HINTS.get(style, _CATALOG_STYLE_HINTS["通用"])
    lines = [
        f"目录偏好：风格「{style}」——{hint}",
        f"全局目标层级约 {level} 级（节点 level 尽量覆盖到该深度）。",
    ]
    # 优先用配置弹窗落库的评分项/依据章名，避免误用规划稿文档标题
    chapters = [c.strip() for c in (catalog_chapters or []) if isinstance(c, str) and c.strip()]
    if not chapters:
        chapters = extract_plan_chapter_titles(plan_text)
    if chapters and chapter_depths:
        detail_parts: list[str] = []
        for idx, title in enumerate(chapters):
            key = str(idx)
            depth = chapter_depths.get(key)
            if isinstance(depth, int) and 3 <= depth <= 7:
                detail_parts.append(f"「第{idx + 1}章 {title}→{depth}级」")
            else:
                detail_parts.append(f"「第{idx + 1}章 {title}→沿用全局」")
        if detail_parts:
            lines.append("分章深度：" + "；".join(detail_parts) + "。")
    return "\n".join(lines) + "\n\n"
