"""工程标章节上下文包：角色 / 工作对象 / 规划节匹配 / 按章装配。

仅面向工程招投标（施工/养护/监理/检测/设计/咨询），不引入货物商贸路径。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy import select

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
from app.domains.projects.enums import industry_needs_confirmation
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
# 评分/需求模糊匹配最低分；低于此阈值视为无命中，不注入无关项
_SCORE_MATCH_THRESHOLD = 2.0

_HEADING_RE = re.compile(r"(?m)^(#{1,3})\s+(.+?)\s*$")
_WS_RE = re.compile(r"\s+")

# 轻量同义词（章名 token ↔ 评分/需求表述）
_LIGHT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "造价": ("成本",),
    "成本": ("造价",),
    "进度": ("工期",),
    "工期": ("进度",),
    "取样": ("采样",),
    "采样": ("取样",),
}

# 项目级角色信号：标题权重高；「审查施工…」仅作工作项，不抬高施工角色
# 检测/监理/设计/咨询 优先于 养护/施工（见 _title_locked_role）
_ROLE_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("检测", ("试验检测", "检测服务", "质量检测", "检测机构", "检测")),
    ("监理", ("监理服务", "工程监理", "施工监理", "监理单位", "监理资质", "监理")),
    ("设计", ("设计服务", "勘察设计", "设计单位", "设计资质", "工程设计")),
    ("咨询", ("工程咨询", "造价咨询", "咨询服务", "咨询单位", "咨询")),
    ("养护", ("养护服务", "公路养护", "道路养护", "养护工程", "养护")),
    ("施工", ("施工总承包", "施工单位", "建筑施工", "施工招标", "工程施工")),
)

# 资格/角色措辞，用于证据区加权
_QUAL_ROLE_RE = re.compile(
    r"(?:投标人|供应商|承包人|服务方)?\s*(?:须|应)?具备.{0,24}?"
    r"(监理|施工|养护|检测|设计|咨询).{0,12}?(?:资质|资格|能力)"
)

# 施工强信号：与「养护」并存时优先判施工（如「养护工程施工招标」）
_CONSTRUCTION_STRONG_RE = re.compile(
    r"施工总承包|施工单位|建筑施工|施工招标|工程施工|养护工程施工"
)


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def _clean(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").strip())


def role_from_project_biz(
    biz_type: str | None,
    biz_subtype: str | None = None,
) -> str | None:
    """已确认工程类别 → 章节角色；未确认/其他返回 None，交由关键词推断。"""
    bt = (biz_type or "").strip()
    if not bt or industry_needs_confirmation(bt):
        return None
    if bt == "监理检测":
        st = (biz_subtype or "").strip()
        if st in ("检测", "监测"):
            return "检测"
        if st in ("监理", "组合", ""):
            return "监理"
        return "监理"
    if bt == "道路养护":
        return "养护"
    if bt in ("道路工程", "市政工程", "桥梁隧道", "房建工程"):
        return "施工"
    return None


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


def _title_locked_role(title: str) -> str | None:
    """标题锁定角色：检测/监理/设计/咨询优先于养护/施工。

    「道路养护质量检测」→ 检测；「养护工程施工招标」→ 施工（非养护）。
    """
    t = _clean(title)
    if not t:
        return None
    # 专业服务角色优先（含短词）
    for role in ("检测", "监理", "设计", "咨询"):
        keys = next(keys for r, keys in _ROLE_SIGNALS if r == role)
        if any(k in t for k in keys) or role in t:
            return role

    has_construction = bool(_CONSTRUCTION_STRONG_RE.search(t))
    has_yanghu = any(
        k in t for k in ("养护服务", "公路养护", "道路养护", "养护工程", "养护")
    )
    # 养护+施工强信号并存时判施工（养护工程作为施工对象）
    if has_construction and has_yanghu:
        return "施工"
    if has_yanghu:
        return "养护"
    if has_construction:
        return "施工"
    return None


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

    locked = _title_locked_role(title)
    if locked:
        return locked

    best_role = "其他"
    best_score = 0
    # 同分时：检测/监理/设计/咨询 优先于 养护/施工
    priority = ("检测", "监理", "设计", "咨询", "养护", "施工")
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
    # 实体对象优先于「…方案」类文件成果（路面/桥梁/设备方案仍归实体）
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
    # 「*方案」 alone 不再默认文件成果；需有明确文书类关键词
    if any(
        k in t
        for k in ("报告", "大纲", "档案", "资料", "文件", "台账", "记录", "总结", "证书")
    ):
        return "文件成果"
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


def _char_bigrams(text: str) -> set[str]:
    s = _clean(text)
    if len(s) < 2:
        return {s} if s else set()
    return {s[i : i + 2] for i in range(len(s) - 1)}


def _expand_synonym_needles(tokens: list[str]) -> list[str]:
    """章名 token + 轻量同义词，去重保序。"""
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        candidates = [tok]
        if tok in _LIGHT_SYNONYMS:
            candidates.extend(_LIGHT_SYNONYMS[tok])
        for key, syns in _LIGHT_SYNONYMS.items():
            if key in tok:
                candidates.append(key)
                candidates.extend(syns)
            for syn in syns:
                if syn in tok:
                    candidates.append(syn)
                    candidates.append(key)
        for c in candidates:
            c = (c or "").strip()
            if c and c not in seen:
                seen.add(c)
                out.append(c)
    return out


def _fuzzy_overlap_score(haystack: str, needles: list[str]) -> float:
    """子串优先，其次字符 bigram / token 重叠；含轻量同义词扩展。"""
    text = haystack or ""
    if not text or not needles:
        return 0.0
    expanded = _expand_synonym_needles(needles)
    text_bigrams = _char_bigrams(text)
    score = 0.0
    seen: set[str] = set()
    for n in expanded:
        if not n or n in seen:
            continue
        seen.add(n)
        if n in text:
            score += float(max(2, min(6, len(n))))
            continue
        nb = _char_bigrams(n)
        if not nb or not text_bigrams:
            continue
        inter = len(nb & text_bigrams)
        ratio = inter / len(nb)
        if ratio >= 0.5 and inter >= 1:
            score += ratio * min(4.0, float(len(n)))
    return score


def _chapter_needles(chapter_title: str, work_object: str) -> list[str]:
    tokens = _title_tokens(chapter_title)
    if work_object and work_object != "其他":
        tokens = list(dict.fromkeys([*tokens, work_object]))
    return tokens


def _filter_overlapping_scores(
    scores: Any,
    *,
    chapter_title: str,
    work_object: str,
    prefer_refs: list[str] | tuple[str, ...] | None = None,
    limit: int = 8,
) -> str:
    items = normalize_score_items(scores)
    if not items:
        return ""
    ref_set = {str(x).strip() for x in (prefer_refs or []) if str(x).strip()}
    if ref_set:
        picked = [it for it in items if str(it.get("id") or "").strip() in ref_set]
        if picked:
            return format_priority_score_details(picked, limit=limit, detail_limit=100)
    tokens = _chapter_needles(chapter_title, work_object)
    ranked: list[tuple[float, dict[str, Any]]] = []
    for item in items:
        blob = f"{item.get('name') or ''} {item.get('detail') or ''} {item.get('section') or ''}"
        sc = _fuzzy_overlap_score(blob, tokens)
        if sc >= _SCORE_MATCH_THRESHOLD:
            ranked.append((sc, item))
    ranked.sort(key=lambda x: x[0], reverse=True)
    picked = [it for _, it in ranked[:limit]]
    if not picked:
        # 无达标重叠时返回空，禁止注入前几条无关评分
        return ""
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
    tokens = _chapter_needles(chapter_title, work_object)
    matched: list[dict[str, Any]] = []
    for item in items:
        blob = f"{item.get('title') or ''} {item.get('detail') or ''} {item.get('work_object') or ''}"
        sc = _fuzzy_overlap_score(blob, tokens)
        if sc >= _SCORE_MATCH_THRESHOLD or (
            work_object != "其他" and item.get("work_object") == work_object
        ):
            matched.append(item)
    if not matched:
        # 无章级词面重叠时仍注入全局短清单，避免管理章空上下文
        return format_requirements_for_prompt(
            scope, purpose="directions", limit=limit, max_chars=1000
        )
    slim = {
        "summary": scope.get("summary"),
        "items": matched[:limit],
    }
    return format_requirements_for_prompt(
        slim, purpose="directions", limit=limit, max_chars=1200
    )




def _window_around_hits(text: str, tokens: list[str], width: int) -> str:
    """在截断预算内优先取命中块扩窗；无命中则文首。"""
    body = text or ""
    if len(body) <= width:
        return body.strip()
    hit_at: int | None = None
    for tok in tokens:
        if not tok:
            continue
        i = body.find(tok)
        if i >= 0:
            hit_at = i if hit_at is None else min(hit_at, i)
    if hit_at is None:
        return body[:width].strip()
    half = max(width // 2, 1)
    start = max(0, hit_at - half)
    end = min(len(body), start + width)
    start = max(0, end - width)
    snippet = body[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(body):
        snippet = snippet + "…"
    return snippet


def _evidence_snippets(
    regions: list[dict[str, Any]],
    *,
    chapter_title: str,
    work_object: str,
    per_region: int = 400,
) -> str:
    """按标题切块 + 轻量相似度取合同/标准窗口；无命中不回退各区文首。

    合同区在 5000 截断之上对命中块扩窗（不做全文入库）。
    """
    tokens = _chapter_needles(chapter_title, work_object)
    ranked: list[tuple[float, str]] = []
    for region in regions:
        key = str(region.get("key") or "")
        if key not in ("procurement", "contract", "front_table"):
            continue
        label = str(region.get("label") or key)
        body = str(region.get("text") or "")
        if not body.strip():
            continue
        # 合同区：整区命中扩窗优先（仍受区域已有 5000 截断约束）
        if key == "contract" and tokens:
            sc = _fuzzy_overlap_score(body[:1200], tokens)
            if sc >= _SCORE_MATCH_THRESHOLD or any(tok in body for tok in tokens):
                snip = _window_around_hits(body, tokens, max(per_region, 600))
                if snip:
                    ranked.append((max(sc, _SCORE_MATCH_THRESHOLD), f"【{label}】{snip}"))
                continue
        chunks: list[str] = []
        buf: list[str] = []
        for line in body.splitlines():
            if _HEADING_RE.match(line) or (not line.strip() and buf):
                if buf:
                    chunks.append("\n".join(buf).strip())
                    buf = []
                if line.strip():
                    buf.append(line)
            else:
                buf.append(line)
        if buf:
            chunks.append("\n".join(buf).strip())
        if not chunks:
            chunks = [body[:per_region]]
        for chunk in chunks:
            if not chunk:
                continue
            sc = _fuzzy_overlap_score(chunk[:800], tokens)
            if sc < _SCORE_MATCH_THRESHOLD:
                if not any(tok in chunk for tok in tokens):
                    continue
                sc = max(sc, _SCORE_MATCH_THRESHOLD)
            snippet = _window_around_hits(chunk, tokens, per_region)
            if snippet:
                ranked.append((sc, f"【{label}】{snippet}"))
    ranked.sort(key=lambda x: x[0], reverse=True)
    parts = [p for _, p in ranked[:3]]
    return "\n".join(parts)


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


__all__ = [
    "PROJECT_ROLES",
    "WORK_OBJECTS",
    "ChapterQuery",
    "assemble_chapter_context",
    "build_chapter_context_pack",
    "extract_plan_sections",
    "format_chapter_context_compact",
    "infer_project_role",
    "infer_work_object",
    "match_plan_section",
    "role_from_project_biz",
]
