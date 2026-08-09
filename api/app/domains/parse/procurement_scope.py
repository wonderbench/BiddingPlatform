"""采购需求范围（非计价 BOQ）：服务/工程共用最小结构。

计价 BOQ 仍走 boq/boq_items；本模块承载范围摘要、服务对象、工作项、成果物等。
当前以规则从采购需求章抽取，供规划链消费；后续可叠 AI 归类。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.parse.evidence_pack import collect_evidence_regions

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_NUM_ITEM_RE = re.compile(r"^\s*(?:#{1,3}\s*)?(\d+)[、\.．]\s*(.+)$")
_SCOPE_LABEL_RE = re.compile(
    r"(?:监理内容|服务内容|采购内容|工作内容|服务范围)\s*[：:]\s*(.+?)(?=\n\s*\d+[\.、]|\n\s*#|\Z)",
    re.S,
)


def _clean(text: str) -> str:
    t = _TAG_RE.sub("", text or "")
    return _WS_RE.sub(" ", t).strip()


def extract_procurement_scope(markdown_text: str) -> dict[str, Any]:
    """从采购需求区域规则抽取 procurement_scope。"""
    regions = collect_evidence_regions(markdown_text or "")
    procurement = next((r for r in regions if r["key"] == "procurement"), None)
    body = procurement["text"] if procurement else (markdown_text or "")[:12000]
    plain = body

    summary = ""
    m = _SCOPE_LABEL_RE.search(plain)
    if m:
        summary = _clean(m.group(1))[:2000]

    items: list[dict[str, Any]] = []
    # 「具体要求」段落后的编号列表（按行）
    req_idx = plain.find("具体要求")
    req_body = plain[req_idx:] if req_idx >= 0 else plain
    for line in req_body.splitlines():
        m = _NUM_ITEM_RE.match(line.strip())
        if not m:
            continue
        title = _clean(m.group(2))
        if len(title) < 4:
            continue
        # 过滤表头噪音
        if title.startswith("序号") or "偏离" in title[:10]:
            continue
        kind = "work_task"
        if any(k in title for k in ("报告", "大纲", "总结", "竣工", "证书", "档案", "资料")):
            kind = "deliverable"
        elif any(k in title for k in ("标准", "规范", "规程")):
            kind = "standard"
        elif any(k in title for k in ("验收", "考核")):
            kind = "acceptance"
        items.append(
            {
                "kind": kind,
                "title": title[:200],
                "detail": title[:800],
                "source": "rule_procurement",
                "confidence": 0.7,
            }
        )
        if len(items) >= 40:
            break

    # 范围摘要里的对象词 → scope_object（轻量）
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
                items.insert(
                    0,
                    {
                        "kind": "scope_object",
                        "title": token,
                        "detail": f"服务对象：{token}",
                        "source": "rule_procurement",
                        "confidence": 0.65,
                    },
                )

    return {
        "summary": summary or None,
        "items": items,
        "source": "rule",
        "item_count": len(items),
    }


def format_procurement_scope_for_prompt(scope: dict[str, Any] | None, *, limit: int = 24) -> str:
    """规划/目录用短文本块。"""
    if not isinstance(scope, dict):
        return ""
    lines: list[str] = []
    summary = str(scope.get("summary") or "").strip()
    if summary:
        lines.append(f"范围摘要：{summary[:800]}")
    items = scope.get("items") if isinstance(scope.get("items"), list) else []
    work = [i for i in items if isinstance(i, dict) and i.get("kind") == "work_task"]
    for i, item in enumerate(work[:limit], start=1):
        title = str(item.get("title") or "").strip()
        if title:
            lines.append(f"{i}. {title[:160]}")
    return "\n".join(lines)
