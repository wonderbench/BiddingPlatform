"""正文术语检查：规则包只读扫描，不修改正文。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


MatchMode = Literal["exact", "contextual"]


@dataclass(frozen=True)
class TerminologyRule:
    rule_id: str
    phrases: tuple[str, ...]
    match_mode: MatchMode
    confidence: Literal["high", "medium"]
    suggestion: str
    rationale: str
    applicable_profiles: tuple[str, ...]
    exemptions: tuple[str, ...]
    source_reference: str


@dataclass(frozen=True)
class TerminologyPack:
    pack_id: str
    version: str
    rules: tuple[TerminologyRule, ...]


# C1 尚无业务签字的工程正反例；生产默认包必须保持为空。
DEFAULT_TERMINOLOGY_PACK = TerminologyPack(
    pack_id="engineering-terminology",
    version="2026-08-20.empty",
    rules=(),
)


def _visible_markdown(text: str) -> str:
    """保留 Markdown 可见文字，屏蔽链接目标、图片 URL 和 HTML 属性。"""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return re.sub(r"<[^>]+>", "", text)


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def scan_text(text: str, pack: TerminologyPack) -> list[dict[str, object]]:
    visible = _visible_markdown(text)
    candidates: list[tuple[int, int, TerminologyRule, str]] = []
    for rule in pack.rules:
        if rule.match_mode != "exact":
            continue
        for phrase in rule.phrases:
            pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(phrase)}(?![A-Za-z0-9_])", re.IGNORECASE)
            for match in pattern.finditer(visible):
                candidates.append((match.start(), match.end(), rule, match.group(0)))
    # 同一起点只保留最长词，避免 "数据" 与 "数据库" 双重预警。
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2].rule_id))
    selected: list[tuple[int, int, TerminologyRule, str]] = []
    for item in candidates:
        if selected and item[0] < selected[-1][1]:
            continue
        selected.append(item)
    findings: list[dict[str, object]] = []
    for start, end, rule, matched in selected:
        line_start = visible.rfind("\n", 0, start) + 1
        line_end = visible.find("\n", end)
        if line_end < 0:
            line_end = len(visible)
        findings.append(
            {
                "rule_id": rule.rule_id,
                "term": rule.phrases[0],
                "matched_text": matched,
                "confidence": rule.confidence,
                "line": _line_number(visible, start),
                "start_offset": start,
                "end_offset": end,
                "excerpt": visible[line_start:line_end].strip()[:240],
                "suggestion": rule.suggestion,
            }
        )
    return findings
