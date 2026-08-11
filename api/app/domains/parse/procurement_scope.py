"""采购需求（RequirementItem）：服务/工程/货物共用最小结构。

计价 BOQ 仍走 boq/boq_items，只是工程项目的一种投影。
本模块承载范围摘要与需求项，供 Step1 展示与 Step2–4 Prompt 统一消费。

工程标优先使用 work_object（路面/桥梁/组织设计等）描述工作对象；
subject_type（services/works/goods）仅作历史兼容字段，勿再据此推断项目角色。
"""

from __future__ import annotations

import re
from typing import Any, Literal

from app.domains.parse.evidence_pack import collect_evidence_regions

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_NUM_ITEM_RE = re.compile(
    r"^\s*(?:#{1,3}\s*)?((?:\d+)|[一二三四五六七八九十]+)[、\.．]\s*(.+)$"
)
_SCOPE_LABEL_RE = re.compile(
    r"(?:监理内容|服务内容|采购内容|工作内容|服务范围)\s*[：:]\s*(.+?)(?=\n\s*\d+[\.、]|\n\s*#|\Z)",
    re.S,
)

_KIND_META: dict[str, tuple[str, str]] = {
    "work_task": ("task", "services"),
    "deliverable": ("deliverable", "services"),
    "scope_object": ("scope", "services"),
    "standard": ("standard", "services"),
    "acceptance": ("acceptance", "services"),
    "resource": ("resource", "services"),
    "commercial": ("commercial", "services"),
}

# 磋商/服务类「第N章 项目需求」常见小节：None=只进摘要，不单列为空壳工作任务
_SECTION_KIND: dict[str, str | None] = {
    "项目背景": None,
    "项目概况": None,
    "项目内容": "work_task",
    "检查对象": "scope_object",
    "检查内容": "work_task",
    "检查方式": "work_task",
    "项目团队要求": "resource",
    "团队要求": "resource",
    "服务期限": "commercial",
    "项目成果": "deliverable",
    "成果要求": "deliverable",
    "付款方式": "commercial",
    "采购内容": "work_task",
    "服务内容": "work_task",
    "工作内容": "work_task",
}

# 标题含这些词且有正文 → 按工作任务展示正文（公告「招标范围」等）
_SCOPE_BODY_TITLE_HINTS = ("招标范围", "工作内容", "服务内容", "采购内容", "检测内容")
# 公告尾部商务/资格段：不再当作服务内容条目
_SCOPE_STOP_TITLE_HINTS = (
    "资格要求",
    "投标人资格",
    "招标文件的获取",
    "投标文件的递交",
    "发布公告",
    "联系方式",
    "异议投诉",
)

_CATEGORY_LABEL: dict[str, str] = {
    "scope": "服务对象",
    "task": "工作任务",
    "deliverable": "成果物",
    "standard": "标准规范",
    "acceptance": "验收要求",
    "resource": "资源",
    "commercial": "商务",
}

Purpose = Literal["plan", "outline", "directions", "chapter", "default"]
SubjectType = Literal["services", "works", "goods"]
_SUBJECT_TYPES: frozenset[str] = frozenset({"services", "works", "goods"})

# 各生成任务对 category 的权重顺序（越前越优先保留）
_PURPOSE_CATEGORY_ORDER: dict[str, tuple[str, ...]] = {
    "plan": ("task", "deliverable", "scope", "standard", "acceptance"),
    "outline": ("task", "deliverable", "scope", "acceptance", "standard"),
    "directions": ("task", "acceptance", "standard", "deliverable", "scope"),
    "chapter": ("task", "acceptance", "standard", "deliverable", "scope"),
    "default": ("task", "deliverable", "scope", "standard", "acceptance"),
}


def _clean(text: str) -> str:
    t = _TAG_RE.sub("", text or "")
    return _WS_RE.sub(" ", t).strip()


def _infer_subject_type(title: str, *, detail: str = "", unit: str = "") -> SubjectType:
    """Legacy 多信号推断 services/works/goods。

    「审查/审核施工组织设计」等是工作对象，不得因含「施工」判为 works。
    项目级工程角色请用 plan.chapter_context.infer_project_role。
    """
    t = f"{title or ''} {detail or ''}"
    u = (unit or "").strip()
    if any(
        k in t
        for k in ("监理", "咨询", "运维", "养护", "巡检", "服务内容", "技术服务")
    ):
        return "services"
    # 审查类工作项：对象可能是施工组织，主体仍是服务/监理侧任务
    if re.search(r"(审查|审核|复核|检查|检验|审定).{0,12}施工", t):
        return "services"
    if u in ("立方米", "m³", "m3", "延长米", "㎡", "m2", "吨·公里"):
        return "works"
    if u in ("台", "套", "件", "吨", "千克", "kg"):
        if any(k in t for k in ("设备", "货物", "物资", "供货", "材料")):
            return "goods"
    if any(k in t for k in ("工程量", "土建", "建筑安装", "分部分项")):
        return "works"
    # 「施工」单独出现且无审查前缀时仍可偏 works；组织设计类除外
    if "施工" in t and not any(k in t for k in ("组织设计", "施组", "审查", "审核")):
        return "works"
    if any(k in t for k in ("设备", "货物", "物资", "供货")):
        return "goods"
    if "服务" in t:
        return "services"
    return "services"


def _infer_work_object_label(title: str, detail: str = "") -> str:
    """轻量工作对象标签；实现与 chapter_context.infer_work_object 对齐。"""
    from app.domains.plan.chapter_context import infer_work_object

    return infer_work_object(title, detail)


def normalize_requirement_item(raw: dict[str, Any]) -> dict[str, Any] | None:
    """将历史 kind 项补齐为 RequirementItem 形态；无效项返回 None。"""
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or "").strip()
    if not title:
        return None
    kind = str(raw.get("kind") or raw.get("category") or "task").strip()
    # 旧 kind 名映射到 category
    if kind in _KIND_META:
        category, _ = _KIND_META[kind]
    else:
        category = kind if kind in _CATEGORY_LABEL else "task"
    if raw.get("category") and str(raw["category"]) in _CATEGORY_LABEL:
        category = str(raw["category"]).strip()
    explicit_st = str(raw.get("subject_type") or "").strip().lower()
    if explicit_st in _SUBJECT_TYPES:
        subject_type: SubjectType = explicit_st  # type: ignore[assignment]
    else:
        subject_type = _infer_subject_type(
            title,
            detail=str(raw.get("detail") or ""),
            unit=str(raw.get("unit") or ""),
        )
    detail = str(raw.get("detail") or title).strip()[:800]
    evidence = raw.get("evidence")
    if evidence is not None:
        evidence = str(evidence).strip()[:120] or None
    conf = raw.get("confidence")
    try:
        confidence = float(conf) if conf is not None else 0.7
    except (TypeError, ValueError):
        confidence = 0.7
    explicit_wo = str(raw.get("work_object") or "").strip()
    work_object = explicit_wo if explicit_wo else _infer_work_object_label(title, detail)
    out: dict[str, Any] = {
        # subject_type：历史兼容字段；工程标展示优先 work_object
        "subject_type": subject_type,
        "work_object": work_object,
        "category": category,
        "kind": kind if kind in _KIND_META else category,  # 兼容旧消费者
        "title": title[:200],
        "detail": detail,
        "source": str(raw.get("source") or "rule").strip()[:40] or "rule",
        "confidence": confidence,
        "evidence": evidence,
    }
    for opt in ("quantity", "unit", "price"):
        if raw.get(opt) not in (None, ""):
            out[opt] = raw[opt]
    return out


def normalize_scope_items(scope: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(scope, dict):
        return []
    items = scope.get("items") if isinstance(scope.get("items"), list) else []
    out: list[dict[str, Any]] = []
    for raw in items:
        item = normalize_requirement_item(raw if isinstance(raw, dict) else {})
        if item:
            out.append(item)
    return out


def _infer_line_kind(title: str) -> str:
    if title.startswith("《") or any(
        k in title for k in ("报告", "大纲", "总结", "竣工", "证书", "档案", "资料", "清单")
    ):
        return "deliverable"
    if any(k in title for k in ("标准", "规范", "规程")):
        return "standard"
    if any(k in title for k in ("验收", "考核")):
        return "acceptance"
    if any(k in title for k in ("社保", "项目组成", "不得更换", "人员变更", "承诺函")):
        return "resource"
    if re.search(r"20\d{2}\s*年", title) and ("月" in title or "开展" in title or "汇总" in title):
        return "commercial"
    return "work_task"


def _clip_title(text: str, limit: int = 160) -> str:
    t = _clean(text)
    if len(t) <= limit:
        return t
    return t[: limit - 1] + "…"


def _make_req_item(
    *,
    kind: str,
    title: str,
    detail: str,
    evidence_hint: str,
) -> dict[str, Any] | None:
    title = _clean(title)
    if len(title) < 4:
        return None
    if title.startswith("序号") or "偏离" in title[:10]:
        return None
    # 空壳小节标题（无正文）不进清单
    if title in _SECTION_KIND and not _clean(detail):
        return None
    detail_text = _clean(detail) or title
    return normalize_requirement_item(
        {
            "kind": kind,
            "title": title[:200],
            "detail": detail_text[:800],
            "source": "rule_procurement",
            "confidence": 0.7,
            "evidence": (title[:80] if evidence_hint == "procurement" else evidence_hint),
        }
    )


def _split_heading_blocks(text: str) -> list[dict[str, str]]:
    """按「1、/一、」标题切开，收集每节正文（供服务类项目需求章）。"""
    blocks: list[dict[str, str]] = []
    cur: dict[str, Any] | None = None
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        m = _NUM_ITEM_RE.match(line)
        if m:
            if cur is not None:
                cur["body"] = _clean("\n".join(cur.pop("body_lines")))
                blocks.append(cur)  # type: ignore[arg-type]
            cur = {
                "title": _clean(m.group(2)).rstrip("：:"),
                "body_lines": [],
            }
            continue
        if cur is not None:
            cur["body_lines"].append(raw_line)
    if cur is not None:
        cur["body"] = _clean("\n".join(cur.pop("body_lines")))
        blocks.append(cur)  # type: ignore[arg-type]
    return blocks  # type: ignore[return-value]


def _extract_numbered_items(text: str, *, evidence_hint: str) -> list[dict[str, Any]]:
    """监理「具体要求」路径：逐行编号条款。"""
    items: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        m = _NUM_ITEM_RE.match(line.strip())
        if not m:
            continue
        title = _clean(m.group(2))
        # 跳过「二、具体要求」这类小节头
        if title.rstrip("：:") in _SECTION_KIND or title.rstrip("：:") == "具体要求":
            continue
        item = _make_req_item(
            kind=_infer_line_kind(title),
            title=title,
            detail=title,
            evidence_hint=evidence_hint,
        )
        if item:
            items.append(item)
        if len(items) >= 40:
            break
    return items


def _extract_section_aware_items(
    text: str, *, evidence_hint: str
) -> tuple[list[dict[str, Any]], str]:
    """无「具体要求」时：小节标题挂正文，避免「工作任务 项目背景」空壳。"""
    items: list[dict[str, Any]] = []
    summary_bits: list[str] = []
    for block in _split_heading_blocks(text):
        title = (block.get("title") or "").strip()
        body = (block.get("body") or "").strip()
        if any(h in title for h in _SCOPE_STOP_TITLE_HINTS):
            break
        if title in _SECTION_KIND:
            kind = _SECTION_KIND[title]
            if kind is None:
                if body:
                    summary_bits.append(body[:800])
                continue
            if not body:
                continue
            # UI 只展示 title：用正文首段作可见标题，小节名保留在 detail 前缀
            item = _make_req_item(
                kind=kind,
                title=_clip_title(body),
                detail=f"{title}：{body}",
                evidence_hint=evidence_hint,
            )
            if item:
                # scope_object 的 title 若是长段落，改用小节名+短摘要更稳
                if kind == "scope_object":
                    item["title"] = _clip_title(f"{title}：{body}", 180)
                    item["work_object"] = title
                items.append(item)
            if len(items) >= 40:
                break
            continue

        # 「2.2招标范围及标段划分」等：有正文则用正文作可见标题
        if body and any(h in title for h in _SCOPE_BODY_TITLE_HINTS):
            item = _make_req_item(
                kind="work_task",
                title=_clip_title(body),
                detail=f"{title}：{body}",
                evidence_hint=evidence_hint,
            )
            if item:
                items.append(item)
            if len(items) >= 40:
                break
            continue

        # 「服务期」短商务事实
        if body and ("服务期" in title or title in ("服务期限", "工期")):
            item = _make_req_item(
                kind="commercial",
                title=_clip_title(f"{title}：{body}", 180),
                detail=body,
                evidence_hint=evidence_hint,
            )
            if item:
                items.append(item)
            continue

        item = _make_req_item(
            kind=_infer_line_kind(title),
            title=title,
            detail=body or title,
            evidence_hint=evidence_hint,
        )
        if item:
            items.append(item)
        if len(items) >= 40:
            break
    return items, " ".join(summary_bits).strip()


def extract_procurement_scope(markdown_text: str) -> dict[str, Any]:
    """从采购需求区域规则抽取 procurement_scope。"""
    regions = collect_evidence_regions(markdown_text or "")
    procurement = next((r for r in regions if r["key"] == "procurement"), None)
    body = procurement["text"] if procurement else (markdown_text or "")[:12000]
    plain = body
    evidence_hint = "procurement"

    summary = ""
    m = _SCOPE_LABEL_RE.search(plain)
    if m:
        summary = _clean(m.group(1))[:2000]

    # 有「具体要求」：沿用监理清单逐条路径；否则按项目需求小节挂正文
    req_idx = plain.find("具体要求")
    extra_summary = ""
    if req_idx >= 0:
        items = _extract_numbered_items(plain[req_idx:], evidence_hint=evidence_hint)
    else:
        items, extra_summary = _extract_section_aware_items(
            plain, evidence_hint=evidence_hint
        )
        if not summary and extra_summary:
            summary = extra_summary[:2000]

    objects: list[str] = []
    if summary:
        for token in (
            "路面",
            "检查井",
            "井蓖",
            "路缘石",
            "排水",
            "伸缩缝",
            "桥梁",
            "花砖",
        ):
            if token in summary and token not in objects:
                objects.append(token)
                item = normalize_requirement_item(
                    {
                        "kind": "scope_object",
                        "title": token,
                        "detail": f"服务对象：{token}",
                        "source": "rule_procurement",
                        "confidence": 0.65,
                        "evidence": evidence_hint,
                    }
                )
                if item:
                    items.insert(0, item)

    return {
        "summary": summary or None,
        "items": items,
        "source": "rule",
        "item_count": len(items),
    }


def format_requirements_for_prompt(
    scope: dict[str, Any] | None,
    *,
    purpose: Purpose = "plan",
    limit: int = 36,
    max_chars: int = 3200,
) -> str:
    """按生成任务加权输出采购需求块；不按 kind 删除类别。"""
    if not isinstance(scope, dict):
        return ""
    lines: list[str] = []
    summary = str(scope.get("summary") or "").strip()
    if summary:
        lines.append(f"范围摘要：{summary[:800]}")

    items = normalize_scope_items(scope)
    if not items:
        return "\n".join(lines)

    order = _PURPOSE_CATEGORY_ORDER.get(purpose, _PURPOSE_CATEGORY_ORDER["default"])
    rank = {cat: i for i, cat in enumerate(order)}
    # 未知类别排最后
    items_sorted = sorted(
        items,
        key=lambda x: (rank.get(str(x.get("category") or ""), 99), -float(x.get("confidence") or 0)),
    )

    # 按类别分组，保证每类至少露头（在总 limit 内）
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for item in items_sorted:
        cat = str(item.get("category") or "task")
        by_cat.setdefault(cat, []).append(item)

    selected: list[dict[str, Any]] = []
    # 第一轮：每类取 1 条
    for cat in order:
        bucket = by_cat.get(cat) or []
        if bucket and len(selected) < limit:
            selected.append(bucket[0])
    # 第二轮：按排序补满
    for item in items_sorted:
        if len(selected) >= limit:
            break
        if item not in selected:
            selected.append(item)

    for i, item in enumerate(selected, start=1):
        cat = str(item.get("category") or "task")
        label = _CATEGORY_LABEL.get(cat, cat)
        wo = str(item.get("work_object") or "").strip()
        st = str(item.get("subject_type") or "").strip()
        # 有明确工作对象时优先展示，避免审查施工→works 类误标
        if wo and wo != "其他":
            tag = f"/{wo}"
        elif st in _SUBJECT_TYPES:
            tag = f"/{st}"
        else:
            tag = ""
        title = str(item.get("title") or "").strip()[:160]
        if title:
            lines.append(f"{i}. [{label}{tag}] {title}")

    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


def format_procurement_scope_for_prompt(
    scope: dict[str, Any] | None,
    *,
    limit: int = 36,
    purpose: Purpose = "plan",
) -> str:
    """兼容旧名：委托 format_requirements_for_prompt。"""
    return format_requirements_for_prompt(scope, purpose=purpose, limit=limit)
