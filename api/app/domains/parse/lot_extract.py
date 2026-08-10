"""多标段/分包启发式识别（L0）。

从招文抽出 lots[] 与共用规则文案；与清单 attachment 锚点配合，供 L1/L2 选择过滤。
零 LLM；识别失败则 lots 为空，单本路径无感。
"""

from __future__ import annotations

import re
from typing import Any

# 第一标段（黄埭片区）…￥：2918513.52
_LOT_LINE_RE = re.compile(
    r"(?P<name>第[一二三四五六七八九十百千零〇两\d]+标段"
    r"（(?P<area>[^）]{1,40})）)"
    r"[^\n]{0,80}?"
    r"(?:￥[：:]\s*|人民币)(?P<budget>[\d,.]+)",
)
# 第一标段…详见附件1
_LOT_ATTACH_RE = re.compile(
    r"(?P<name>第[一二三四五六七八九十百千零〇两\d]+标段"
    r"（[^）]{1,40}）)"
    r"[^。\n]{0,40}详见附件\s*(?P<att>\d+)",
)
# 磋商/服务类：分包1 人民币28.5 万元（允许「分包 2」空格）
_LOT_PACKAGE_BUDGET_RE = re.compile(
    r"(?P<name>分包\s*(?P<num>[一二三四五六七八九十百千零〇两\d]+))"
    r"[^\n]{0,40}?"
    r"(?:￥[：:]\s*|人民币)\s*(?P<budget>[\d,.]+)",
)
# 可选片区简述：分包1：南京、无锡… / 分包1 对南京、无锡…
_LOT_PACKAGE_BRIEF_RE = re.compile(
    r"分包\s*(?P<num>[一二三四五六七八九十百千零〇两\d]+)\s*"
    r"(?:[：:]|对+)\s*(?P<areas>[^\n；;。]{2,80})"
)
# **附件1：…（黄埭片区）清单…**
_ATTACH_HEAD_RE = re.compile(
    r"附件\s*(?P<att>\d+)\s*[：:]\s*(?P<title>[^\n*]{4,120})",
)


def extract_lots_heuristic(markdown_text: str) -> dict[str, Any]:
    """返回 {lots, lot_rules, quality 片段}。"""
    text = markdown_text or ""
    if not text.strip():
        return {"lots": [], "lot_rules": None, "lot_source": "empty"}

    plain = _strip_noise(text)
    head = plain[:24000]
    rules = _extract_rules(head)

    # 标段名 → attachment
    attach_by_name: dict[str, str] = {}
    for m in _LOT_ATTACH_RE.finditer(plain):
        attach_by_name[m.group("name").strip()] = f"附件{m.group('att')}"

    lots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in _LOT_LINE_RE.finditer(head):
        name = m.group("name").strip()
        if name in seen:
            continue
        seen.add(name)
        budget = m.group("budget").replace(",", "")
        att = attach_by_name.get(name)
        lots.append(
            {
                "id": f"lot-{len(lots) + 1}",
                "name": name,
                "brief": (m.group("area") or "").strip() or None,
                "budget": budget,
                "attachment": att,
                "end_date": None,
            }
        )

    # 工程「第N标段」未命中时，再认磋商「分包N + 人民币」预算行
    if not lots:
        briefs = _package_briefs(head)
        for m in _LOT_PACKAGE_BUDGET_RE.finditer(head):
            num = (m.group("num") or "").strip()
            name = f"分包{num}"
            if name in seen:
                continue
            seen.add(name)
            budget = m.group("budget").replace(",", "")
            lots.append(
                {
                    "id": f"lot-{len(lots) + 1}",
                    "name": name,
                    "brief": briefs.get(num),
                    "budget": budget,
                    "attachment": None,
                    "end_date": None,
                }
            )

    # 无预算行时，用附件标题兜底合成 lots
    if not lots:
        lots = _lots_from_attachments(plain)
        source = "attachment_heads" if lots else "empty"
    else:
        # 仅当文中已有「详见附件N」映射时，按序号补齐缺失 attachment
        if attach_by_name:
            for i, lot in enumerate(lots):
                if not lot.get("attachment"):
                    lot["attachment"] = f"附件{i + 1}"
        source = "budget_lines"

    return {
        "lots": lots,
        "lot_rules": rules,
        "lot_source": source,
        "lot_count": len(lots),
    }


def _package_briefs(head: str) -> dict[str, str]:
    """分包序号 → 片区简述（可选补全）。"""
    out: dict[str, str] = {}
    for m in _LOT_PACKAGE_BRIEF_RE.finditer(head):
        num = (m.group("num") or "").strip()
        areas = _SPACE_RE.sub(" ", (m.group("areas") or "").strip())[:60]
        if num and areas and num not in out:
            out[num] = areas
    return out


def _lots_from_attachments(plain: str) -> list[dict[str, Any]]:
    lots: list[dict[str, Any]] = []
    seen_att: set[str] = set()
    for m in _ATTACH_HEAD_RE.finditer(plain):
        att = f"附件{m.group('att')}"
        if att in seen_att:
            continue
        if "清单" not in m.group("title"):
            continue
        seen_att.add(att)
        title = _SPACE_RE.sub(" ", m.group("title")).strip()[:80]
        lots.append(
            {
                "id": f"lot-{len(lots) + 1}",
                "name": title,
                "brief": None,
                "budget": None,
                "attachment": att,
                "end_date": None,
            }
        )
        if len(lots) >= 8:
            break
    return lots


def _extract_rules(head: str) -> str | None:
    m = re.search(
        r"[^。\n]{0,60}(?:可以选择多个标段|中标标段数量不超过一个)[^。\n]{10,400}。",
        head,
    )
    if not m:
        return None
    start = max(0, m.start() - 40)
    chunk = head[start : m.end() + 120]
    i = chunk.find("本项目")
    if i >= 0:
        chunk = chunk[i:]
    return chunk.strip()[:500]


_SPACE_RE = re.compile(r"\s+")
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_noise(text: str) -> str:
    s = _TAG_RE.sub("", text)
    s = s.replace("**", "").replace("<strong>", "").replace("</strong>", "")
    return s
