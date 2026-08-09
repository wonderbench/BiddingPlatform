"""工程标章节上下文包：角色 / 工作对象 / 规划节匹配 / 按章装配。

仅面向工程招投标（施工/养护/监理/检测/设计/咨询），不引入货物商贸路径。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.evidence_pack import collect_evidence_regions
from app.domains.parse.models import ParseResult
from app.domains.parse.procurement_scope import (
    format_requirements_for_prompt,
    normalize_scope_items,
)
from app.domains.parse.score_items import normalize_score_items
from app.domains.plan.context import extract_hard_facts, format_hard_facts_block
from app.domains.plan.context_budget import assemble_named_blocks, format_priority_score_details
from app.domains.projects.models import Project

PROJECT_ROLES: tuple[str, ...] = ("施工", "养护", "监理", "检测", "设计", "咨询", "其他")
WORK_OBJECTS: tuple[str, ...] = (
    "路面",
    "桥梁",
    "排水",
    "材料",
    "设备",
    "文件成果",
    "组织设计",
    "其他",
)

_CHAPTER_CONTEXT_BUDGET = 3500

_HEADING_RE = re.compile(r"(?m)^(#{1,3})\s+(.+?)\s*$")
_WS_RE = re.compile(r"\s+")

# 项目级角色信号：标题权重高；「审查施工…」仅作工作项，不抬高施工角色
_ROLE_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("监理", ("监理服务", "工程监理", "施工监理", "监理单位", "监理资质", "监理")),
    ("养护", ("养护服务", "养护工程", "公路养护", "道路养护", "养护")),
    ("检测", ("试验检测", "检测服务", "质量检测", "检测机构", "检测")),
    ("设计", ("设计服务", "勘察设计", "设计单位", "设计资质", "工程设计")),
    ("咨询", ("工程咨询", "造价咨询", "咨询服务", "咨询单位", "咨询")),
    ("施工", ("施工总承包", "施工单位", "建筑施工", "施工招标", "工程施工")),
)

# 资格/角色措辞，用于证据区加权
_QUAL_ROLE_RE = re.compile(
    r"(?:投标人|供应商|承包人|服务方)?\s*(?:须|应)?具备.{0,24}?"
    r"(监理|施工|养护|检测|设计|咨询).{0,12}?(?:资质|资格|能力)"
)


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def _clean(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").strip())


def _score_role_text(text: str, *, title_boost: bool = False) -> dict[str, int]:
    """对一段文本累计角色分；title_boost 时命中权重加倍。"""
    scores = {r: 0 for r in PROJECT_ROLES if r != "其他"}
    body = text or ""
    if not body.strip():
        return scores
    weight = 3 if title_boost else 1
    for role, keys in _ROLE_SIGNALS:
        for key in keys:
            if key in body:
                # 长关键词优先计一次即可
                scores[role] += weight * (2 if len(key) >= 4 else 1)
                break
    for m in _QUAL_ROLE_RE.finditer(body):
        role = m.group(1)
        if role in scores:
            scores[role] += weight * 2
    return scores


def infer_project_role(
    *,
    project_title: str,
    overview: dict[str, Any] | None = None,
    md_excerpt: str = "",
    evidence_regions: list[dict[str, Any]] | None = None,
) -> str:
    """多信号推断工程域项目角色；工作项「审查施工组织设计」不得把监理项目翻成施工。"""
    totals = {r: 0 for r in PROJECT_ROLES if r != "其他"}
    title = _clean(project_title)

    # 标题优先：明确「监理服务」等不得被正文施工字样覆盖
    title_scores = _score_role_text(title, title_boost=True)
    for k, v in title_scores.items():
        totals[k] += v

    ov = overview if isinstance(overview, dict) else {}
    summary = _clean(str(ov.get("summary") or ov.get("desc") or ""))
    facts = ov.get("facts") if isinstance(ov.get("facts"), dict) else {}
    fact_bits = " ".join(
        str(facts.get(k) or "")
        for k in ("project_name", "scope", "scale", "purchaser")
    )
    scope = ov.get("procurement_scope") if isinstance(ov.get("procurement_scope"), dict) else {}
    scope_summary = _clean(str(scope.get("summary") or ""))

    # 概况与采购范围摘要：排除纯工作项列表标题，避免「审查施工…」抬高施工
    overview_blob = " ".join(x for x in (summary, fact_bits, scope_summary) if x)
    # 剥离常见「审查/审核…施工…」工作项措辞后再计施工信号
    overview_for_role = re.sub(
        r"(审查|审核|复核|检查|检验|审定).{0,8}施工.{0,12}",
        " ",
        overview_blob,
    )
    for k, v in _score_role_text(overview_for_role).items():
        totals[k] += v

    # 证据区：公告/前附表资格措辞权重较高；采购需求正文降权
    for region in evidence_regions or []:
        if not isinstance(region, dict):
            continue
        key = str(region.get("key") or "")
        text = str(region.get("text") or "")[:4000]
        if key in ("announcement", "front_table", "cover"):
            boost = 2
        elif key == "procurement":
            text = re.sub(r"(审查|审核|复核|检查|检验|审定).{0,8}施工.{0,12}", " ", text)
            boost = 1
        else:
            boost = 1
        partial = _score_role_text(text)
        for k, v in partial.items():
            totals[k] += v * boost

    if md_excerpt:
        md_clean = re.sub(
            r"(审查|审核|复核|检查|检验|审定).{0,8}施工.{0,12}",
            " ",
            md_excerpt[:6000],
        )
        for k, v in _score_role_text(md_clean).items():
            totals[k] += v

    # 标题已锁定监理/养护等时，施工分不得反超
    locked = None
    for role in ("监理", "养护", "检测", "设计", "咨询"):
        if any(k in title for k in next(keys for r, keys in _ROLE_SIGNALS if r == role)):
            locked = role
            break
        # 短词兜底（标题含「监理」）
        if role in title:
            locked = role
            break
    if locked:
        return locked

    best_role = "其他"
    best_score = 0
    # 同分时按工程角色常见优先级
    priority = ("监理", "养护", "检测", "设计", "咨询", "施工")
    for role in priority:
        score = totals.get(role, 0)
        if score > best_score:
            best_score = score
            best_role = role
    return best_role if best_score > 0 else "其他"


def infer_work_object(title: str, detail: str = "") -> str:
    """推断本章/本项的工作对象（被审查/实施的对象），不是采购主体类型。"""
    t = f"{title or ''} {detail or ''}"
    if any(k in t for k in ("组织设计", "施工组织", "施组")):
        return "组织设计"
    if any(
        k in t
        for k in ("报告", "大纲", "档案", "资料", "文件", "台账", "记录", "方案", "总结", "证书")
    ):
        return "文件成果"
    if "桥梁" in t or "桥面" in t or "伸缩缝" in t:
        return "桥梁"
    if "排水" in t or "检查井" in t or "雨水" in t or "污水" in t:
        return "排水"
    if "路面" in t or "沥青" in t or "水泥砼面" in t or "路缘" in t:
        return "路面"
    if any(k in t for k in ("设备", "仪器", "机械", "车辆")):
        return "设备"
    if any(k in t for k in ("材料", "钢筋", "水泥", "沥青混合料", "砂石")):
        return "材料"
    return "其他"


def extract_plan_sections(plan_md: str) -> list[tuple[str, str]]:
    """将规划 Markdown 拆成 (heading, body) 列表。"""
    text = plan_md or ""
    if not text.strip():
        return []
    matches = list(_HEADING_RE.finditer(text))
    if not matches:
        return []
    sections: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        heading = _clean(m.group(2))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if heading:
            sections.append((heading, body))
    return sections


def _title_tokens(title: str) -> list[str]:
    """粗分中文标题词，去掉常见序号前缀。"""
    s = _clean(title)
    s = re.sub(r"^[一二三四五六七八九十百千零〇两\d]+[、\.．]\s*", "", s)
    s = re.sub(r"^[（(][一二三四五六七八九十\d]+[）)]\s*", "", s)
    # 2+ 汉字片段
    parts = re.findall(r"[\u4e00-\u9fff]{2,}", s)
    return parts or ([s] if s else [])


def match_plan_section(sections: list[tuple[str, str]], chapter_title: str) -> str:
    """模糊/包含匹配规划节正文；无命中返回空串，绝不回退 plan[:2000]。"""
    needle = _clean(chapter_title)
    if not needle or not sections:
        return ""
    tokens = _title_tokens(needle)

    best_body = ""
    best_score = 0
    for heading, body in sections:
        h = _clean(heading)
        score = 0
        if needle and (needle in h or h in needle):
            score += 10
        for tok in tokens:
            if tok and tok in h:
                score += max(2, min(6, len(tok)))
        # 正文中出现章名也给弱分，但低于标题命中
        if needle and needle in (body or "")[:400]:
            score += 1
        if score > best_score:
            best_score = score
            best_body = body or ""
    if best_score < 2:
        return ""
    return best_body.strip()


def _overlap_score(haystack: str, needles: list[str]) -> int:
    text = haystack or ""
    score = 0
    for n in needles:
        if n and n in text:
            score += max(1, min(5, len(n) // 2))
    return score


def _filter_overlapping_scores(
    scores: Any,
    *,
    chapter_title: str,
    work_object: str,
    limit: int = 8,
) -> str:
    items = normalize_score_items(scores)
    if not items:
        return ""
    tokens = _title_tokens(chapter_title)
    if work_object and work_object != "其他":
        tokens = list(dict.fromkeys([*tokens, work_object]))
    ranked: list[tuple[int, dict[str, Any]]] = []
    for item in items:
        blob = f"{item.get('name') or ''} {item.get('detail') or ''} {item.get('section') or ''}"
        sc = _overlap_score(blob, tokens)
        if sc > 0:
            ranked.append((sc, item))
    ranked.sort(key=lambda x: x[0], reverse=True)
    picked = [it for _, it in ranked[:limit]]
    if not picked:
        # 无重叠时不硬塞全文，仅给短索引前几项作弱提示
        return format_priority_score_details(items[:4], limit=4, detail_limit=80)
    return format_priority_score_details(picked, limit=limit, detail_limit=100)


def _filter_overlapping_requirements(
    scope: dict[str, Any] | None,
    *,
    chapter_title: str,
    work_object: str,
    limit: int = 12,
) -> str:
    if not isinstance(scope, dict):
        return ""
    items = normalize_scope_items(scope)
    tokens = _title_tokens(chapter_title)
    if work_object and work_object != "其他":
        tokens = list(dict.fromkeys([*tokens, work_object]))
    matched: list[dict[str, Any]] = []
    for item in items:
        blob = f"{item.get('title') or ''} {item.get('detail') or ''} {item.get('work_object') or ''}"
        if _overlap_score(blob, tokens) > 0 or (
            work_object != "其他" and item.get("work_object") == work_object
        ):
            matched.append(item)
    if not matched:
        # 无章级重叠时返回空，避免把全量采购需求塞进每章
        return ""
    slim = {
        "summary": scope.get("summary"),
        "items": matched[:limit],
    }
    return format_requirements_for_prompt(
        slim, purpose="directions", limit=limit, max_chars=1200
    )


def _evidence_snippets(
    regions: list[dict[str, Any]],
    *,
    chapter_title: str,
    work_object: str,
    per_region: int = 400,
) -> str:
    tokens = _title_tokens(chapter_title)
    if work_object and work_object != "其他":
        tokens.append(work_object)
    parts: list[str] = []
    for region in regions:
        key = str(region.get("key") or "")
        if key not in ("procurement", "contract", "front_table"):
            continue
        label = str(region.get("label") or key)
        text = str(region.get("text") or "")
        # 优先截取含章名/对象的窗口
        hit_at = -1
        for tok in tokens:
            i = text.find(tok)
            if i >= 0 and (hit_at < 0 or i < hit_at):
                hit_at = i
        if hit_at >= 0:
            start = max(0, hit_at - 40)
            chunk = text[start : start + per_region]
        else:
            chunk = text[: per_region // 2]
        chunk = chunk.strip()
        if chunk:
            parts.append(f"【{label}】{chunk}")
        if len(parts) >= 3:
            break
    return "\n".join(parts)


def format_chapter_context_compact(pack: dict[str, Any]) -> str:
    """将上下文包压成可嵌入 chapters_payload 的短文本。"""
    lines: list[str] = []
    role = str(pack.get("project_role") or "").strip()
    obj = str(pack.get("work_object") or "").strip()
    if role or obj:
        lines.append(f"角色={role or '其他'}｜对象={obj or '其他'}")
    for key, label in (
        ("plan_section", "规划节"),
        ("score_details", "相关评分"),
        ("requirements", "相关需求"),
        ("standards", "标准/合同"),
        ("hard_facts", "硬事实"),
    ):
        val = str(pack.get(key) or "").strip()
        if val:
            lines.append(f"{label}：{val}")
    return "\n".join(lines).strip()


def build_chapter_context_pack(
    db: Session,
    project_id: str,
    *,
    chapter_title: str,
    plan_text: str,
    project_role: str | None = None,
) -> dict[str, Any]:
    """按章装配上下文块；总长经 assemble_named_blocks 压到约 3500 字内。"""
    project = db.get(Project, project_id)
    row = db.get(ParseResult, project_id)
    overview: dict[str, Any] = {}
    scores: Any = []
    md_excerpt = ""
    md_full = ""
    regions: list[dict[str, Any]] = []
    scope: dict[str, Any] | None = None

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

    role = (project_role or "").strip()
    if role not in PROJECT_ROLES:
        role = infer_project_role(
            project_title=title,
            overview=overview,
            md_excerpt=md_excerpt,
            evidence_regions=regions,
        )
    work_object = infer_work_object(chapter_title)

    sections = extract_plan_sections(plan_text or "")
    plan_section = match_plan_section(sections, chapter_title)

    score_details = _filter_overlapping_scores(
        scores, chapter_title=chapter_title, work_object=work_object
    )
    requirements = _filter_overlapping_requirements(
        scope, chapter_title=chapter_title, work_object=work_object
    )
    standards = _evidence_snippets(
        regions, chapter_title=chapter_title, work_object=work_object
    )

    summary = str(overview.get("summary") or "") or None
    facts = extract_hard_facts(
        title=title or None,
        summary=summary,
        md_excerpt=md_full or md_excerpt or None,
    )
    hard = format_hard_facts_block(facts)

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
    }


__all__ = [
    "PROJECT_ROLES",
    "WORK_OBJECTS",
    "build_chapter_context_pack",
    "extract_plan_sections",
    "format_chapter_context_compact",
    "infer_project_role",
    "infer_work_object",
    "match_plan_section",
]
