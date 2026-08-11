"""多区域招文证据包：供概况事实抽取，避免只喂单章。

区域：文首封面、招标公告、须知前附表、采购需求、合同条款（截断）。
规则可先从证据包拔出硬事实，再交给 LLM 补全/归纳。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.region_locate import (
    is_cross_ref_title,
    is_true_chapter_title,
    pick_plain_anchor_start,
)

_ATX_CHAPTER_RE = re.compile(
    r"(?m)^(#{1,3})\s+(?:\*\*|<strong>)?(?P<title>[^\n]+)"
)
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
# 无「第N章」时，采购区仍须止于须知/评标/合同/资格段，避免吞入公告尾与须知套话
_PROCUREMENT_STOP_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?(?:"
    r"第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
    r"|(?:[0-9一二三四五六七八九十]+[、\.．]\s*)?投标人资格要求"
    r"|(?:[0-9一二三四五六七八九十]+[、\.．]\s*)?投标人资格"
    r"|投标人须知"
    r"|投标须知"
    r"|须知前附表"
    r"|评标办法"
    r"|评分标准"
    r"|专用合同条款"
    r"|通用合同条款"
    r"|合同条款"
    r"|投标文件格式"
    r")"
)

# 采购区强锚：真需求章 / 招标范围；弱锚仅作兜底，易误命中须知「1.1 项目概况」
_PROCUREMENT_STRONG_ANCHORS: tuple[str, ...] = (
    "采购需求",
    "项目需求",
    "服务需求",
    "招标范围",
)
_PROCUREMENT_WEAK_ANCHORS: tuple[str, ...] = ("工程概况", "项目概况")
# 须知正文套话标题：编号 + 概况，不作采购区
_NOTICE_OVERVIEW_TITLE_RE = re.compile(
    r"^\d+(?:\.\d+)+\s*(?:项目概况|工程概况)\s*$"
)

_REGION_SPECS: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("cover", (), 2800),  # 文首
    ("announcement", ("招标公告", "采购公告", "投标邀请"), 5000),
    ("front_table", ("投标须知前附表", "须知前附表", "前附表"), 8000),
    # 「项目需求」覆盖磋商/服务类真章；句中「最终采购需求和提交」由 region_locate 过滤
    (
        "procurement",
        _PROCUREMENT_STRONG_ANCHORS + _PROCUREMENT_WEAK_ANCHORS,
        6000,
    ),
    ("contract", ("政府采购合同", "合同专用", "专用合同条款", "合同条款"), 5000),
)

_PROJECT_NO_RE = re.compile(
    r"(?:项目编号|采购编号|招标编号)\s*[：:]\s*([A-Za-z0-9][A-Za-z0-9\-_/]{3,})"
)
_BUDGET_RE = re.compile(
    r"(?:预算金额|最高限价|采购限价|监理服务采购限价)"
    r"(?P<label>[^\n]{0,24}?)"
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>万元|元)?"
)
_PURCHASER_RE = re.compile(r"采购人\s*[：:]\s*([^\n（(]{2,60})")
_LOCATION_RE = re.compile(r"(?:建设地点|项目地点|服务地点)\s*[：:]\s*([^\n]{2,40})")
_DURATION_RE = re.compile(
    r"(?:服务期限|工期|服务期)\s*[：:]\s*([^\n]{2,60})"
)
_NAME_RE = re.compile(r"(?:项目名称)\s*[：:]\s*([^\n]{4,120})")
_SCALE_RE = re.compile(
    r"(?:建筑安装费|建安费|工程规模|投资额)"
    r"(?P<label>[^\n]{0,12}?)"
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>万元|元)?"
)
_UNIT_IN_LABEL_RE = re.compile(r"(万元|元)")


def _unit_from_match(*, label: str, unit: str | None) -> str | None:
    """优先数字后单位；否则读标签内「万元/元」。不确定则返回 None（禁止默认元）。"""
    if unit:
        return unit
    m = _UNIT_IN_LABEL_RE.search(label or "")
    return m.group(1) if m else None


def _chapter_slice(text: str, start: int, limit: int) -> str:
    """截到下一真章；从本行之后搜索，避免当前「第N章」自命中。"""
    line_end = text.find("\n", start)
    if line_end < 0:
        line_end = len(text)
    rest = text[line_end + 1 :]
    m = _NEXT_CHAPTER_RE.search(rest)
    end = line_end + 1 + m.start() if m else min(len(text), start + limit)
    if end <= start + 40:
        end = min(len(text), start + limit)
    return text[start:end][:limit]


def _procurement_chapter_slice(text: str, start: int, limit: int) -> str:
    """采购区截取：真章或须知/评标/合同边界即停。"""
    line_end = text.find("\n", start)
    if line_end < 0:
        line_end = len(text)
    rest = text[line_end + 1 :]
    m = _PROCUREMENT_STOP_RE.search(rest)
    end = line_end + 1 + m.start() if m else min(len(text), start + limit)
    if end <= start + 40:
        end = min(len(text), start + limit)
    return text[start:end][:limit]


def _is_notice_boilerplate_overview_title(title: str) -> bool:
    """投标人须知「1.1 项目概况」套话，禁止当作采购/服务内容区。"""
    t = re.sub(r"[*#_（）()\s]+", " ", (title or "").strip())
    t = re.sub(r"\s+", " ", t).strip()
    return bool(_NOTICE_OVERVIEW_TITLE_RE.match(t))


def _title_has_anchor(title: str, anchors: tuple[str, ...]) -> bool:
    return any(a in title for a in anchors)


def _find_region_start(text: str, anchors: tuple[str, ...]) -> int | None:
    if not anchors:
        return 0
    true_hits: list[int] = []
    soft_hits: list[int] = []
    for m in _ATX_CHAPTER_RE.finditer(text):
        title = (m.group("title") or "").strip()
        if is_cross_ref_title(title):
            continue
        if "偏离" in title or "响应表" in title:
            continue
        if not _title_has_anchor(title, anchors):
            continue
        if is_true_chapter_title(title):
            true_hits.append(m.start())
        else:
            soft_hits.append(m.start())
    if true_hits:
        return true_hits[-1]
    if soft_hits:
        return soft_hits[-1]
    # 纯文本锚点：复用 region_locate（含句中伪锚过滤）
    return pick_plain_anchor_start(text, anchors)


def _find_procurement_region_start(text: str) -> int | None:
    """采购/服务内容区：强锚优先；弱「项目概况」跳过须知套话并取靠前命中。

    公路检测等标常无「招标范围」而无「采购需求」章；若取最后一个「项目概况」，
    会落到投标人须知正文套话（招标投标法…见前附表）。
    """
    raw = text or ""
    strong_true: list[int] = []
    strong_soft: list[int] = []
    weak_true: list[int] = []
    weak_soft: list[int] = []
    for m in _ATX_CHAPTER_RE.finditer(raw):
        title = (m.group("title") or "").strip()
        if is_cross_ref_title(title):
            continue
        if "偏离" in title or "响应表" in title:
            continue
        is_strong = _title_has_anchor(title, _PROCUREMENT_STRONG_ANCHORS)
        is_weak = _title_has_anchor(title, _PROCUREMENT_WEAK_ANCHORS)
        if not is_strong and not is_weak:
            continue
        # 仅弱锚时丢弃须知编号概况；强锚（含「项目概况与招标范围」）保留
        if is_weak and not is_strong and _is_notice_boilerplate_overview_title(title):
            continue
        bucket_true = strong_true if is_strong else weak_true
        bucket_soft = strong_soft if is_strong else weak_soft
        if is_true_chapter_title(title):
            bucket_true.append(m.start())
        else:
            bucket_soft.append(m.start())
    if strong_true:
        return strong_true[-1]
    if strong_soft:
        return strong_soft[-1]
    if weak_true:
        return weak_true[-1]
    if weak_soft:
        # 公告区概况靠前；须知套话已过滤，取最早命中
        return weak_soft[0]
    # 纯文本：先强锚，再弱锚
    start = pick_plain_anchor_start(raw, _PROCUREMENT_STRONG_ANCHORS)
    if start is not None:
        return start
    return pick_plain_anchor_start(raw, _PROCUREMENT_WEAK_ANCHORS)


def collect_evidence_regions(markdown_text: str) -> list[dict[str, Any]]:
    """返回 [{key, label, text, chars}]，缺区跳过。

    采购区仍走强/弱锚定位（须知「项目概况」套话过滤）；
    章节地图仅供评分等模块按角色取章，避免误标合同章覆盖需求章。
    """
    text = markdown_text or ""
    labels = {
        "cover": "文首封面",
        "announcement": "招标公告",
        "front_table": "须知前附表",
        "procurement": "采购需求",
        "contract": "合同条款",
    }
    out: list[dict[str, Any]] = []
    for key, anchors, limit in _REGION_SPECS:
        if key == "cover":
            chunk = text[:limit]
        else:
            start = (
                _find_procurement_region_start(text)
                if key == "procurement"
                else _find_region_start(text, anchors)
            )
            if start is None:
                continue
            chunk = (
                _procurement_chapter_slice(text, start, limit)
                if key == "procurement"
                else _chapter_slice(text, start, limit)
            )
        chunk = chunk.strip()
        if len(chunk) < 40:
            continue
        out.append(
            {
                "key": key,
                "label": labels.get(key, key),
                "text": chunk,
                "chars": len(chunk),
            }
        )
    return out


def build_evidence_pack(markdown_text: str, *, max_chars: int = 16000) -> str:
    """拼接多区域证据，供事实 LLM；超长按区域均分截断。"""
    regions = collect_evidence_regions(markdown_text)
    if not regions:
        raw = (markdown_text or "")[:max_chars]
        return raw
    # 先按自然长度，超限再压缩
    parts = [f"【{r['label']}】\n{r['text']}" for r in regions]
    pack = "\n\n".join(parts)
    if len(pack) <= max_chars:
        return pack
    per = max(max_chars // max(len(regions), 1) - 20, 800)
    parts = [f"【{r['label']}】\n{r['text'][:per]}" for r in regions]
    return "\n\n".join(parts)[:max_chars]


def bootstrap_facts_from_text(markdown_text: str) -> dict[str, Any]:
    """规则硬事实：不依赖 LLM，失败回退时仍可保留编号/预算等。"""
    pack = build_evidence_pack(markdown_text, max_chars=20000)
    facts: dict[str, Any] = {
        "project_name": None,
        "project_no": None,
        "purchaser": None,
        "location": None,
        "lot": None,
        "scope": None,
        "scale": None,
        "duration": None,
        "budget": None,
        "standards": [],
        "acceptance": [],
        "mandatory_constraints": [],
    }
    m = _PROJECT_NO_RE.search(pack)
    if m:
        facts["project_no"] = m.group(1).strip()
    m = _NAME_RE.search(pack)
    if m:
        facts["project_name"] = m.group(1).strip()[:120]
    m = _PURCHASER_RE.search(pack)
    if m:
        facts["purchaser"] = m.group(1).strip()[:80]
    m = _LOCATION_RE.search(pack)
    if m:
        facts["location"] = m.group(1).strip()[:80]
    m = _DURATION_RE.search(pack)
    if m:
        facts["duration"] = m.group(1).strip()[:80]
    m = _BUDGET_RE.search(pack)
    if m:
        num = m.group("num")
        unit = _unit_from_match(label=m.group("label") or "", unit=m.group("unit"))
        # 单位未知时只保留数字，禁止默认「元」造成万倍误差
        facts["budget"] = f"{num}{unit}" if unit else num
    m = _SCALE_RE.search(pack)
    if m:
        num = m.group("num")
        unit = _unit_from_match(label=m.group("label") or "", unit=m.group("unit"))
        facts["scale"] = f"建安费 {num}{unit}" if unit else f"建安费 {num}"
    return facts


def merge_facts(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """合并事实：overlay 非空标量覆盖 base（允许 AI 纠正规则误值）；列表追加去重。"""
    out = dict(base or {})
    for key, val in (overlay or {}).items():
        if isinstance(val, list):
            cur = list(out.get(key) or []) if isinstance(out.get(key), list) else []
            for item in val:
                s = str(item).strip()
                if s and s not in cur:
                    cur.append(s)
            out[key] = cur[:20]
        elif isinstance(val, str) and val.strip():
            # 非空 overlay 始终覆盖（含纠正缺单位的预算等）
            out[key] = val.strip()
        elif val is not None and out.get(key) in (None, "", []):
            out[key] = val
    # 预算：纯数字保持未知单位，不发明「元」
    return out
