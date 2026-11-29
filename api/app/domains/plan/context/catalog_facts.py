"""规划上下文：目录依据、解析块与硬事实抽取。"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import normalize_score_items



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
