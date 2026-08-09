"""多区域招文证据包：供概况事实抽取，避免只喂单章。

区域：文首封面、招标公告、须知前附表、采购需求、合同条款（截断）。
规则可先从证据包拔出硬事实，再交给 LLM 补全/归纳。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.region_locate import is_cross_ref_title, is_true_chapter_title

_ATX_CHAPTER_RE = re.compile(
    r"(?m)^(#{1,3})\s+(?:\*\*|<strong>)?(?P<title>[^\n]+)"
)
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)

_REGION_SPECS: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("cover", (), 2800),  # 文首
    ("announcement", ("招标公告", "采购公告", "投标邀请"), 5000),
    ("front_table", ("投标须知前附表", "须知前附表", "前附表"), 8000),
    ("procurement", ("采购需求", "工程概况", "项目概况", "服务需求"), 6000),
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
    rest = text[start:]
    m = _NEXT_CHAPTER_RE.search(rest[1:] if len(rest) > 1 else "")
    end = start + 1 + m.start() if m else min(len(text), start + limit)
    if end <= start + 40:
        end = min(len(text), start + limit)
    return text[start:end][:limit]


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
        if not any(a in title for a in anchors):
            continue
        if is_true_chapter_title(title):
            true_hits.append(m.start())
        else:
            soft_hits.append(m.start())
    if true_hits:
        return true_hits[-1]
    if soft_hits:
        return soft_hits[-1]
    # 纯文本锚点
    positions: list[int] = []
    for a in anchors:
        cursor = 0
        while True:
            i = text.find(a, cursor)
            if i < 0:
                break
            line = text[max(0, i - 20) : i + 40]
            if "偏离" not in line and not is_cross_ref_title(line):
                positions.append(i)
            cursor = i + len(a)
    return positions[-1] if positions else None


def collect_evidence_regions(markdown_text: str) -> list[dict[str, Any]]:
    """返回 [{key, label, text, chars}]，缺区跳过。"""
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
            start = _find_region_start(text, anchors)
            if start is None:
                continue
            chunk = _chapter_slice(text, start, limit)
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
