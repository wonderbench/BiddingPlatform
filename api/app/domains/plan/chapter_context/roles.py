"""章节上下文：项目角色与工作对象推断。"""

from __future__ import annotations

import re
from typing import Any


from app.domains.projects.enums import industry_needs_confirmation
from app.domains.plan.chapter_context.text import _clean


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
