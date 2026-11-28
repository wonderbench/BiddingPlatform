"""分段质检：按章确定性规则（无 LLM），fingerprint 去重。

规则宁缺毋滥：事实冲突/废标遗漏只在能可靠识别时报告。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.chapters.errors import ChapterNotFoundError
from app.domains.chapters.handlers import _effective_score_refs
from app.domains.chapters.models import Chapter
from app.domains.chapters.repository import ChapterRepository
from app.domains.chapters.schemas import (
    ChapterQcFindingPublic,
    ChapterQcPublic,
    ProjectQcPublic,
)
from app.domains.outline.models import OutlineNode
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import FactStatus
from app.domains.projects.models import ProjectFact

# 重复段落最小长度（去标点空白后）与近似重复阈值
_DUP_MIN_CHARS = 40
_DUP_NEAR_RATIO = 0.95
_DUP_MAX_PARAGRAPHS = 200
# 字数偏离：低于 50% 或高于 200% 目标
_WORDS_LOW_RATIO = 0.5
_WORDS_HIGH_RATIO = 2.0
# 废标项名称二元组在正文中的覆盖率下限
_VETO_BIGRAM_RATIO = 0.35

_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(个月|日历天|日历日|天|日)")
# 正文里只认紧跟「工期」类词的数字，避免把「保修期 24 个月」当工期
_DURATION_IN_TEXT_RE = re.compile(
    r"(?:总工期|计划工期|合同工期|施工工期|工期)[^。；;\n]{0,10}?"
    r"(\d+(?:\.\d+)?)\s*(个月|日历天|日历日|天|日)"
)
_QUOTED_NAME_RE = re.compile(r"[“《「\"]([^”》」\"\n]{6,60})[”》」\"]")
_NON_TEXT_RE = re.compile(r"[\s，。、；：！？,.;:!?（）()\[\]【】《》「」“”\"'`*_#>|\-]+")

_AddFn = Callable[[str, str, str, str], None]


def _fingerprint(rule_id: str, chapter_id: str, evidence: str) -> str:
    raw = f"{rule_id}|{chapter_id}|{evidence}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _to_days(num: str, unit: str) -> float:
    value = float(num)
    return value * 30 if unit == "个月" else value


def _norm(text: str) -> str:
    return _NON_TEXT_RE.sub("", text)


def _paragraphs(text: str) -> list[str]:
    """正文段落：跳过标题、表格行、图片与代码围栏。"""
    out: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block or block.startswith(("#", "|", "![", "```")):
            continue
        out.append(block)
    return out


def _veto_terms(item: dict[str, Any]) -> list[str]:
    """废标项关键词：名称分段 + 详情中的引号词。"""
    name = str(item.get("name") or "").strip()
    terms = [seg for seg in re.split(r"[，,、；;：:\s]+|及|和|与|或", name) if len(seg) >= 2]
    detail = str(item.get("detail") or "")
    terms += re.findall(r"[“「《]([^”」》\n]{2,20})[”」》]", detail)
    return terms


def _veto_responded(item: dict[str, Any], text: str) -> bool:
    """关键词命中，或名称二元组覆盖率达阈值即视为已响应（宁可漏报不误报）。"""
    if any(t in text for t in _veto_terms(item)):
        return True
    name = _norm(str(item.get("name") or ""))
    grams = {name[i : i + 2] for i in range(len(name) - 1)}
    if not grams:
        return True
    hit = sum(1 for g in grams if g in text)
    return hit / len(grams) >= _VETO_BIGRAM_RATIO


@dataclass
class _ProjectQcContext:
    facts: dict[str, str] = field(default_factory=dict)
    veto_items: list[dict[str, Any]] = field(default_factory=list)
    nodes: dict[str, OutlineNode] = field(default_factory=dict)


def _load_json_list(raw: str | None) -> list[Any]:
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _build_context(db: Session, project_id: str) -> _ProjectQcContext:
    facts = {
        f.fact_key: (f.fact_value or "").strip()
        for f in db.scalars(
            select(ProjectFact).where(
                ProjectFact.project_id == project_id,
                ProjectFact.status == FactStatus.CONFIRMED.value,
            )
        )
    }
    veto_items: list[dict[str, Any]] = []
    parse = db.get(ParseResult, project_id)
    if parse is not None:
        for raw in _load_json_list(parse.veto_json):
            if isinstance(raw, dict) and str(raw.get("name") or "").strip():
                veto_items.append(raw)
        # 评分表里标 category=veto 的项同样视为废标响应
        for raw in _load_json_list(parse.scores_json):
            if (
                isinstance(raw, dict)
                and str(raw.get("category") or "").lower() == "veto"
                and str(raw.get("name") or "").strip()
            ):
                veto_items.append(raw)
    nodes = {n.id: n for n in OutlineRepository(db).list_flat(project_id)}
    return _ProjectQcContext(facts=facts, veto_items=veto_items, nodes=nodes)


def _qc_chapter(ctx: _ProjectQcContext, chapter: Chapter) -> ChapterQcPublic:
    text = chapter.content_md or ""
    node = ctx.nodes.get(chapter.outline_node_id)
    findings: list[ChapterQcFindingPublic] = []
    seen: set[str] = set()

    def add(rule_id: str, severity: str, message: str, evidence: str = "") -> None:
        fp = _fingerprint(rule_id, chapter.id, evidence or message)
        if fp in seen:
            return
        seen.add(fp)
        findings.append(
            ChapterQcFindingPublic(
                rule_id=rule_id,
                severity=severity,
                message=message,
                evidence=evidence or None,
                fingerprint=fp,
            )
        )

    if not text.strip():
        add("empty_content", "error", "章节正文为空")
    else:
        # 已确认事实未出现
        for key in ("project_name", "project_no", "purchaser"):
            val = ctx.facts.get(key, "")
            if len(val) >= 2 and val not in text:
                add("fact_missing", "warning", f"已确认事实「{key}」未在本章出现", val[:80])
        _check_duration(ctx, text, add)
        _check_project_name(ctx, text, add)
        _check_veto(ctx, node, text, add)
        _check_veto_mention(ctx, text, add)
        _check_duplicates(text, add)
        _check_word_count(node, text, add)

    return ChapterQcPublic(
        chapter_id=chapter.id,
        chapter_title=node.title if node else None,
        finding_count=len(findings),
        findings=findings,
    )


def _check_duration(ctx: _ProjectQcContext, text: str, add: _AddFn) -> None:
    m = _DURATION_RE.search(ctx.facts.get("duration", ""))
    if m is None:
        return
    expected = _to_days(m.group(1), m.group(2))
    for hit in _DURATION_IN_TEXT_RE.finditer(text):
        got = _to_days(hit.group(1), hit.group(2))
        # 月与天互换按 30 天/月，允许 5% 误差；同单位须相等
        if abs(got - expected) > max(expected * 0.05, 0.01):
            add(
                "fact_duration_conflict",
                "error",
                f"本章工期「{hit.group(0)[-12:]}」与已确认工期「{ctx.facts['duration']}」不一致",
                hit.group(0)[:80],
            )


def _check_project_name(ctx: _ProjectQcContext, text: str, add: _AddFn) -> None:
    name = ctx.facts.get("project_name", "")
    if len(name) < 6:
        return
    for m in _QUOTED_NAME_RE.finditer(text):
        cand = m.group(1).strip()
        if not cand.endswith(("项目", "工程")) or cand == name:
            continue
        # 简称（是全称的子串）不报；高度相似但不同才视为名称写错
        if cand in name or name in cand:
            continue
        if SequenceMatcher(None, cand, name).ratio() >= 0.8:
            add(
                "fact_name_variant",
                "warning",
                f"项目名称「{cand}」与已确认名称「{name}」不一致",
                cand[:80],
            )


def _check_veto(ctx: _ProjectQcContext, node: OutlineNode | None, text: str, add: _AddFn) -> None:
    if node is None or not ctx.veto_items:
        return
    refs = _effective_score_refs(node, ctx.nodes)
    if not refs:
        return
    by_key: dict[str, dict[str, Any]] = {}
    for item in ctx.veto_items:
        for key in (str(item.get("id") or "").strip(), str(item.get("name") or "").strip()):
            if key:
                by_key.setdefault(key, item)
    seen_names: set[str] = set()
    for ref in refs:
        item = by_key.get(ref)
        if item is None:
            continue
        name = str(item["name"]).strip()
        if name in seen_names:
            continue
        seen_names.add(name)
        if not _veto_responded(item, text):
            add("veto_response_missing", "error", f"本章应响应废标项「{name}」，但未见相关表述", name[:80])


def _check_veto_mention(ctx: _ProjectQcContext, text: str, add: _AddFn) -> None:
    """正文提及废标项名称却无任何禁止性表述（保留的历史规则）。"""
    if re.search(r"(不得|禁止|不发生|杜绝)", text):
        return
    for item in ctx.veto_items[:20]:
        name = str(item["name"]).strip()
        if name in text:
            add("veto_mention", "warning", f"正文提及废标项「{name}」但未见禁止性表述", name[:80])


def _check_duplicates(text: str, add: _AddFn) -> None:
    paras = [(p, _norm(p)) for p in _paragraphs(text)]
    paras = [(p, n) for p, n in paras if len(n) >= _DUP_MIN_CHARS][:_DUP_MAX_PARAGRAPHS]
    reported: set[int] = set()
    for i, (para, norm_i) in enumerate(paras):
        if i in reported:
            continue
        for j in range(i + 1, len(paras)):
            norm_j = paras[j][1]
            if norm_i == norm_j:
                dup = True
            else:
                matcher = SequenceMatcher(None, norm_i, norm_j, autojunk=False)
                dup = (
                    matcher.real_quick_ratio() >= _DUP_NEAR_RATIO
                    and matcher.quick_ratio() >= _DUP_NEAR_RATIO
                    and matcher.ratio() >= _DUP_NEAR_RATIO
                )
            if dup:
                reported.add(j)
                add("duplicate_paragraph", "warning", f"第 {i + 1} 段与第 {j + 1} 段内容重复", para[:60])


def _check_word_count(node: OutlineNode | None, text: str, add: _AddFn) -> None:
    target = int(node.target_words or 0) if node else 0
    if target <= 0:
        return
    actual = len(re.sub(r"\s+", "", text))
    if actual < target * _WORDS_LOW_RATIO:
        add("word_count_low", "warning", f"正文约 {actual} 字，不足目标 {target} 字的 50%", f"{actual}/{target}")
    elif actual > target * _WORDS_HIGH_RATIO:
        add("word_count_high", "warning", f"正文约 {actual} 字，超过目标 {target} 字的 200%", f"{actual}/{target}")


def run_chapter_qc(db: Session, user: User, project_id: str, chapter_id: str) -> ChapterQcPublic:
    assert_project_access(db, user, project_id, write=False)
    chapter = ChapterRepository(db).get_for_project(project_id, chapter_id)
    if chapter is None:
        raise ChapterNotFoundError()
    return _qc_chapter(_build_context(db, project_id), chapter)


def run_project_qc_unchecked(db: Session, project_id: str) -> ProjectQcPublic:
    """全部有正文的章节；调用方负责项目权限校验。空章不计入（未写作不是质检问题）。"""
    ctx = _build_context(db, project_id)
    chapters = [
        c for c in ChapterRepository(db).list_for_project(project_id) if (c.content_md or "").strip()
    ]
    order = {nid: idx for idx, nid in enumerate(ctx.nodes)}
    chapters.sort(key=lambda c: order.get(c.outline_node_id, len(order)))
    results = [_qc_chapter(ctx, c) for c in chapters]
    counts = {"error": 0, "warning": 0, "info": 0}
    for r in results:
        for f in r.findings:
            counts[f.severity] += 1
    return ProjectQcPublic(
        chapter_count=len(results),
        total_findings=sum(counts.values()),
        error_count=counts["error"],
        warning_count=counts["warning"],
        info_count=counts["info"],
        chapters=results,
    )


def run_project_qc(db: Session, user: User, project_id: str) -> ProjectQcPublic:
    assert_project_access(db, user, project_id, write=False)
    return run_project_qc_unchecked(db, project_id)
