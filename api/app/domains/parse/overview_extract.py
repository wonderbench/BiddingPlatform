"""quality 档：用 LLM 将招文整理为可写标的工程概况。

切片 C：结构化 extract / chunk / merge；summary_md → overview.summary。
失败不阻断主路径，保留启发式 summary。测试默认 mock chat，禁止实调。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.parse.llm_call import parse_llm_json, record_parse_usage
from app.domains.parse.llm_schemas import (
    OverviewFactsLlmOutput,
    OverviewSummaryLlmOutput,
)
from app.domains.parse.region_locate import pick_atx_start, pick_plain_anchor_start
from app.domains.projects.models import Project
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts.industry import industry_profile_label
from app.integrations.llm.prompts.parse import (
    render_overview_facts,
    render_overview_summary_from_facts,
)
from app.domains.parse.evidence_pack import (
    bootstrap_facts_from_text,
    build_evidence_pack,
    merge_facts,
)
from app.domains.parse.procurement_scope import extract_procurement_scope
import json as _json

logger = logging.getLogger(__name__)

# 单段喂模上限；超长概况章拆多段后合并。light 档整段跳过 LLM。
_CHUNK_LIMIT = 20000
_CHUNK_OVERLAP = 600
_MAX_CHUNKS = 6
_OVERVIEW_ANCHORS = (
    "采购需求",
    "项目需求",
    "招标书",
    "技术要求",
    "工程概况",
    "项目概况",
    "服务需求",
    "项目基本情况",
)
_ATX_OVERVIEW_RE = re.compile(
    r"(?m)^(#{1,3})\s+"
    r"(?:\*\*|<strong>)?"
    r"(?P<title>[^\n]{0,80}?(?:采购需求|项目需求|招标书|技术要求|工程概况|项目概况|服务需求|项目基本情况)[^\n]*)"
)
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
_ATTACH_END_RE = re.compile(
    r"(?m)^(?:\*\*)?\s*附件\s*[0-9一二三四五六七八九十]+"
    r"|^#{1,3}\s+(?:\*\*)?附件"
)
_SCORE_CHAPTER_END_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?[^\n]{0,80}?(?:评分标准|评标办法|综合评分|评分细则|评标标准)"
)


def _overview_region_text(markdown_text: str) -> str:
    """截取概况相关正文：ATX 真章优先，止于下一章、附件或评分章。

    丢弃「见/对应第五章」类条款引用，避免只喂到须知短段。
    """
    text = markdown_text or ""
    if not text.strip():
        return ""

    start = pick_atx_start(text, _ATX_OVERVIEW_RE)
    if start is None:
        start = pick_plain_anchor_start(text, _OVERVIEW_ANCHORS)

    if start is None:
        if len(text) <= _CHUNK_LIMIT * 2:
            return text
        half = _CHUNK_LIMIT
        return f"{text[:half]}\n…（中间已省略）\n{text[-half:]}"

    # 从本标题行之后再找截止点，避免把当前「第N章」自身当成下一章
    line_end = text.find("\n", start)
    if line_end < 0:
        line_end = len(text)
    rest = text[line_end + 1 :]
    end_rel_candidates: list[int] = []
    m_ch = _NEXT_CHAPTER_RE.search(rest)
    if m_ch:
        end_rel_candidates.append(m_ch.start())
    m_att = _ATTACH_END_RE.search(rest)
    if m_att:
        end_rel_candidates.append(m_att.start())
    m_score = _SCORE_CHAPTER_END_RE.search(rest)
    if m_score:
        end_rel_candidates.append(m_score.start())
    end = (
        line_end + 1 + min(end_rel_candidates)
        if end_rel_candidates
        else len(text)
    )
    return text[start:end]


def _window_for_overview(markdown_text: str, limit: int = _CHUNK_LIMIT) -> str:
    """兼容旧单窗路径：区域过长时截到 limit。"""
    region = _overview_region_text(markdown_text)
    if len(region) <= limit:
        return region
    return region[:limit] + "\n…（后文已截断）"


def _iter_overview_chunks(
    region: str,
    *,
    limit: int = _CHUNK_LIMIT,
    overlap: int = _CHUNK_OVERLAP,
    max_chunks: int = _MAX_CHUNKS,
) -> list[str]:
    """将概况区域切成有重叠的多段。"""
    text = region or ""
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    step = max(limit - overlap, limit // 2)
    i = 0
    while i < len(text) and len(chunks) < max_chunks:
        end = min(len(text), i + limit)
        piece = text[i:end]
        if i > 0:
            piece = "…（接上段）\n" + piece
        if end < len(text) and len(chunks) + 1 < max_chunks:
            piece = piece + "\n…（下段续）"
        chunks.append(piece)
        if end >= len(text):
            return chunks
        i += step

    if chunks and i < len(text):
        tail = text[max(0, len(text) - limit) :]
        chunks[-1] = ("…（接上段）\n" + tail) if len(text) > limit else tail
    return chunks


def _project_biz_type(db: Session, project_id: str | None) -> str | None:
    if not project_id:
        return None
    project = db.get(Project, project_id)
    if project is None:
        return None
    return (project.biz_type or "").strip() or None


def _source_metadata(*, title: str, biz_type: str | None) -> str:
    parts = [f"方案名称参考：{title or '（未知）'}"]
    if biz_type:
        parts.append(f"工程类别：{biz_type}")
    return "\n".join(parts)


def enrich_structure_with_llm_overview(
    db: Session,
    *,
    user_id: str | None,
    markdown_text: str,
    structure: dict[str, Any],
    job_id: str | None = None,
    project_id: str | None = None,
    quality_tier: str = "quality",
    model_ref: str | None = None,
) -> dict[str, Any]:
    """概况：规则硬事实 →（quality）事实 LLM → 概况正文 LLM。

    事实与正文解耦：正文失败时仍保留已抽到的 facts。
    """
    overview = dict(structure.get("overview") or {})
    quality = dict(structure.get("quality") or {})
    rule_facts = bootstrap_facts_from_text(markdown_text or "")
    # 规则硬事实始终可写入（不覆盖已有非空）
    if any(v for k, v in rule_facts.items() if k not in ("standards", "acceptance", "mandatory_constraints") and v):
        overview["facts"] = merge_facts(overview.get("facts") or {}, rule_facts)
        quality["overview_rule_facts"] = True

    # 采购需求范围（非计价 BOQ）：与概况事实并行落库
    try:
        scope = extract_procurement_scope(markdown_text or "")
        if scope.get("summary") or scope.get("items"):
            overview["procurement_scope"] = scope
            quality["procurement_scope_extract"] = "rule"
            quality["procurement_scope_item_count"] = scope.get("item_count") or 0
            # 回填 facts.scope，避免空 scope
            if scope.get("summary"):
                overview["facts"] = merge_facts(
                    overview.get("facts") or {},
                    {"scope": str(scope["summary"])[:500]},
                )
    except Exception:  # noqa: BLE001
        logger.exception("采购需求范围规则抽取失败")

    pack = build_evidence_pack(markdown_text or "")
    quality["overview_pack_chars"] = len(pack)
    # 兼容旧字段：仍记录单章区域长度
    region = _overview_region_text(markdown_text or "")
    quality["overview_region_chars"] = len(region)

    if quality_tier == "light":
        quality["overview_extract"] = "skipped_light"
        structure = dict(structure)
        structure["overview"] = overview
        structure["quality"] = quality
        return structure

    if not user_id or not (markdown_text or "").strip():
        structure = dict(structure)
        structure["overview"] = overview
        structure["quality"] = quality
        return structure

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.plan_model_ref if defaults else None
    if not default_ref and defaults:
        default_ref = defaults.write_model_ref

    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref,
            default_ref=default_ref,
        )
    except LlmError:
        logger.info("跳过概况 LLM：未配置可用模型 user=%s", user_id)
        quality["overview_extract"] = "rule_facts" if overview.get("facts") else "skipped_no_model"
        structure = dict(structure)
        structure["overview"] = overview
        structure["quality"] = quality
        return structure

    title = str(overview.get("title") or "")
    biz_type = _project_biz_type(db, project_id)
    meta = _source_metadata(title=title, biz_type=biz_type)
    industry_label = industry_profile_label(biz_type)
    facts_payload = dict(overview.get("facts") or {})
    missing_fields: list[str] = []
    last_rendered = None
    last_llm: LlmResult | None = None
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    facts_ok = False
    summary = ""

    # —— 1) 多区域事实 LLM ——
    try:
        rendered = render_overview_facts(
            tender_excerpt=pack or region,
            source_metadata=meta,
            biz_type=biz_type,
        )
        last_rendered = rendered
        dto_facts, llm_out, _, vstat = parse_llm_json(
            resolved=resolved,
            rendered=rendered,
            model=OverviewFactsLlmOutput,
            kind="概况事实",
            timeout_sec=60.0,
            db=db,
            user_id=user_id,
            job_id=job_id,
            project_id=project_id,
        )
        last_llm = llm_out
        facts_payload = merge_facts(facts_payload, dto_facts.facts.model_dump())
        missing_fields = list(dto_facts.missing_fields)
        facts_ok = True
        prompt_tokens += llm_out.usage.prompt_tokens
        completion_tokens += llm_out.usage.completion_tokens
        total_tokens += llm_out.usage.total_tokens
        record_parse_usage(
            db,
            user_id=user_id,
            resolved=resolved,
            rendered=rendered,
            llm_out=llm_out,
            operation="extract_overview_facts",
            status="succeeded",
            job_id=job_id,
            project_id=project_id,
            validation_status=vstat,
            industry_profile=industry_label,
        )
    except LlmError as exc:
        logger.warning("概况事实 LLM 失败，保留规则事实：%s", exc.message)
        quality["overview_facts_error"] = (exc.message or "llm_error")[:240]
        quality["overview_facts_error_code"] = getattr(exc, "code", None) or "llm_error"
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="extract_overview_facts",
            status="failed",
            error_code="llm_error",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            prompt_key=last_rendered.key if last_rendered else None,
            prompt_version=last_rendered.version if last_rendered else None,
            rendered_prompt_hash=last_rendered.prompt_hash if last_rendered else None,
            requested_max_tokens=last_rendered.max_tokens if last_rendered else None,
            finish_reason=last_llm.finish_reason if last_llm else None,
            industry_profile=industry_label,
            validation_status="failed",
        )

    # 事实先落结构，正文失败也不丢
    if facts_payload:
        overview["facts"] = facts_payload
        if missing_fields:
            overview["missing_fields"] = missing_fields

    # —— 2) 基于事实生成概况正文 ——
    if facts_payload and any(
        (isinstance(v, str) and v.strip()) or (isinstance(v, list) and v)
        for v in facts_payload.values()
    ):
        try:
            facts_json = _json.dumps(facts_payload, ensure_ascii=False)
            sum_rendered = render_overview_summary_from_facts(
                facts_json=facts_json,
                source_metadata=meta,
            )
            last_rendered = sum_rendered
            dto_sum, llm_out, _, vstat = parse_llm_json(
                resolved=resolved,
                rendered=sum_rendered,
                model=OverviewSummaryLlmOutput,
                kind="概况正文",
                timeout_sec=60.0,
                db=db,
                user_id=user_id,
                job_id=job_id,
                project_id=project_id,
            )
            last_llm = llm_out
            summary = dto_sum.summary_md
            if len(summary) < 80:
                raise LlmError("概况正文过短")
            prompt_tokens += llm_out.usage.prompt_tokens
            completion_tokens += llm_out.usage.completion_tokens
            total_tokens += llm_out.usage.total_tokens
            record_parse_usage(
                db,
                user_id=user_id,
                resolved=resolved,
                rendered=sum_rendered,
                llm_out=llm_out,
                operation="extract_overview_summary",
                status="succeeded",
                job_id=job_id,
                project_id=project_id,
                validation_status=vstat,
                industry_profile=industry_label,
            )
        except LlmError as exc:
            logger.warning("概况正文 LLM 失败，保留事实：%s", exc.message)
            quality["overview_summary_error"] = (exc.message or "llm_error")[:240]
            actor = db.get(User, user_id)
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=project_id,
                job_id=job_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="extract_overview_summary",
                status="failed",
                error_code="llm_error",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                prompt_key=last_rendered.key if last_rendered else None,
                prompt_version=last_rendered.version if last_rendered else None,
                rendered_prompt_hash=last_rendered.prompt_hash if last_rendered else None,
                requested_max_tokens=last_rendered.max_tokens if last_rendered else None,
                finish_reason=last_llm.finish_reason if last_llm else None,
                industry_profile=industry_label,
                validation_status="failed",
            )

    structure = dict(structure)
    overview = dict(overview)
    if summary and facts_ok:
        overview["summary"] = summary
        overview["summary_source"] = "llm"
        quality["overview_extract"] = "llm"
    elif summary and not facts_ok:
        # 摘要成功但事实失败：保留摘要，完成度标 llm_partial（不可假绿灯）
        overview["summary"] = summary
        overview["summary_source"] = "llm"
        quality["overview_extract"] = "llm_partial"
    elif facts_ok or facts_payload:
        # 正文失败但事实在：不覆盖启发式 summary
        quality["overview_extract"] = "facts_only" if facts_ok else "rule_facts"
    else:
        quality["overview_extract"] = "failed"
    quality["overview_facts_status"] = "succeeded" if facts_ok else (
        "failed" if quality.get("overview_facts_error") else "skipped"
    )
    quality["overview_model"] = resolved.model_id
    quality["overview_chunks"] = 1
    quality["overview_chunks_ok"] = (1 if facts_ok else 0) + (1 if summary else 0)
    structure["overview"] = overview
    structure["quality"] = quality
    return structure
