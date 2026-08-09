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
from app.domains.parse.llm_call import dto_to_json_text, parse_llm_json, record_parse_usage
from app.domains.parse.llm_schemas import OverviewChunkLlmOutput, OverviewLlmOutput
from app.domains.parse.region_locate import pick_atx_start, pick_plain_anchor_start
from app.domains.projects.models import Project
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts.industry import industry_profile_label
from app.integrations.llm.prompts.parse import (
    render_overview_chunk,
    render_overview_extract,
    render_overview_merge,
)

logger = logging.getLogger(__name__)

# 单段喂模上限；超长概况章拆多段后合并。light 档整段跳过 LLM。
_CHUNK_LIMIT = 20000
_CHUNK_OVERLAP = 600
_MAX_CHUNKS = 6
_OVERVIEW_ANCHORS = (
    "采购需求",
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
    r"(?P<title>[^\n]{0,80}?(?:采购需求|招标书|技术要求|工程概况|项目概况|服务需求|项目基本情况)[^\n]*)"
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

    rest = text[start + 1 :]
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
    end = start + 1 + min(end_rel_candidates) if end_rel_candidates else len(text)
    line_end = text.find("\n", start)
    if line_end < 0:
        line_end = len(text)
    if end <= line_end:
        end = len(text)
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
    """高质量档整理概况；light 或失败时原样返回启发式 summary。"""
    if quality_tier == "light":
        quality = dict(structure.get("quality") or {})
        quality["overview_extract"] = "skipped_light"
        structure = dict(structure)
        structure["quality"] = quality
        return structure

    if not user_id or not (markdown_text or "").strip():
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
        return structure

    overview = dict(structure.get("overview") or {})
    title = str(overview.get("title") or "")
    biz_type = _project_biz_type(db, project_id)
    meta = _source_metadata(title=title, biz_type=biz_type)
    region = _overview_region_text(markdown_text)
    chunks = _iter_overview_chunks(region)
    if not chunks:
        return structure

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    succeeded_chunks = 0
    summary = ""
    facts_payload: dict[str, Any] | None = None
    missing_fields: list[str] = []
    last_rendered = None
    last_llm: LlmResult | None = None
    validation_status = "pass"
    industry_label = industry_profile_label(biz_type)

    try:
        if len(chunks) == 1:
            rendered = render_overview_extract(
                tender_excerpt=chunks[0],
                source_metadata=meta,
                biz_type=biz_type,
            )
            last_rendered = rendered
            dto, llm_out, _, validation_status = parse_llm_json(
                resolved=resolved,
                rendered=rendered,
                model=OverviewLlmOutput,
                kind="概况",
                timeout_sec=60.0,
                db=db,
                user_id=user_id,
                job_id=job_id,
                project_id=project_id,
            )
            last_llm = llm_out
            summary = dto.summary_md
            facts_payload = dto.facts.model_dump()
            missing_fields = list(dto.missing_fields)
            if len(summary) < 80:
                raise LlmError("概况 LLM 输出过短")
            prompt_tokens = llm_out.usage.prompt_tokens
            completion_tokens = llm_out.usage.completion_tokens
            total_tokens = llm_out.usage.total_tokens
            succeeded_chunks = 1
            record_parse_usage(
                db,
                user_id=user_id,
                resolved=resolved,
                rendered=rendered,
                llm_out=llm_out,
                operation="extract_overview",
                status="succeeded",
                job_id=job_id,
                project_id=project_id,
                validation_status=validation_status,
                industry_profile=industry_label,
            )
        else:
            notes: list[str] = []
            for idx, chunk in enumerate(chunks, start=1):
                try:
                    rendered = render_overview_chunk(
                        tender_chunk=chunk,
                        chunk_index=idx,
                        chunk_total=len(chunks),
                    )
                    last_rendered = rendered
                    dto_chunk, llm_out, _, vstat = parse_llm_json(
                        resolved=resolved,
                        rendered=rendered,
                        model=OverviewChunkLlmOutput,
                        kind="概况分窗",
                        timeout_sec=60.0,
                        db=db,
                        user_id=user_id,
                        job_id=job_id,
                        project_id=project_id,
                    )
                    last_llm = llm_out
                    if vstat == "repaired":
                        validation_status = "repaired"
                    record_parse_usage(
                        db,
                        user_id=user_id,
                        resolved=resolved,
                        rendered=rendered,
                        llm_out=llm_out,
                        operation="extract_overview",
                        status="succeeded",
                        job_id=job_id,
                        project_id=project_id,
                        validation_status=vstat,
                        industry_profile=industry_label,
                    )
                except LlmError as exc:
                    logger.warning(
                        "概况段 %s/%s 失败：%s", idx, len(chunks), exc.message
                    )
                    if last_rendered is not None:
                        record_parse_usage(
                            db,
                            user_id=user_id,
                            resolved=resolved,
                            rendered=last_rendered,
                            llm_out=last_llm
                            or LlmResult(content="", usage=LlmUsage()),
                            operation="extract_overview",
                            status="failed",
                            job_id=job_id,
                            project_id=project_id,
                            error_code="llm_error",
                            validation_status="failed",
                            industry_profile=industry_label,
                        )
                    continue
                note = dto_to_json_text(dto_chunk)
                if len(note) < 20:
                    logger.warning("概况段 %s/%s 要点过短，跳过", idx, len(chunks))
                    continue
                notes.append(note)
                prompt_tokens += llm_out.usage.prompt_tokens
                completion_tokens += llm_out.usage.completion_tokens
                total_tokens += llm_out.usage.total_tokens
                succeeded_chunks += 1

            if not notes:
                raise LlmError("概况多窗均未产出可用要点")

            joined = "\n\n---\n\n".join(
                f"【窗口 {i}/{len(notes)}】\n{block}"
                for i, block in enumerate(notes, start=1)
            )
            merge_rendered = render_overview_merge(
                chunk_results=joined,
                source_metadata=meta,
                biz_type=biz_type,
            )
            last_rendered = merge_rendered
            merge_dto, merge_out, _, vstat = parse_llm_json(
                resolved=resolved,
                rendered=merge_rendered,
                model=OverviewLlmOutput,
                kind="概况合并",
                timeout_sec=60.0,
                db=db,
                user_id=user_id,
                job_id=job_id,
                project_id=project_id,
            )
            last_llm = merge_out
            if vstat == "repaired":
                validation_status = "repaired"
            summary = merge_dto.summary_md
            facts_payload = merge_dto.facts.model_dump()
            missing_fields = list(merge_dto.missing_fields)
            if len(summary) < 80:
                raise LlmError("概况合并输出过短")
            prompt_tokens += merge_out.usage.prompt_tokens
            completion_tokens += merge_out.usage.completion_tokens
            total_tokens += merge_out.usage.total_tokens
            record_parse_usage(
                db,
                user_id=user_id,
                resolved=resolved,
                rendered=merge_rendered,
                llm_out=merge_out,
                operation="extract_overview",
                status="succeeded",
                job_id=job_id,
                project_id=project_id,
                validation_status=vstat,
                industry_profile=industry_label,
            )
    except LlmError as exc:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="extract_overview",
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
        logger.warning("概况 LLM 失败，保留启发式：%s", exc.message)
        quality = dict(structure.get("quality") or {})
        quality["overview_extract"] = "failed"
        quality["overview_region_chars"] = len(region)
        structure["quality"] = quality
        return structure
    except Exception:
        logger.exception("概况 LLM 异常，保留启发式")
        quality = dict(structure.get("quality") or {})
        quality["overview_extract"] = "failed"
        quality["overview_region_chars"] = len(region)
        structure["quality"] = quality
        return structure

    structure = dict(structure)
    overview = dict(overview)
    overview["summary"] = summary
    overview["summary_source"] = "llm"
    if facts_payload is not None:
        overview["facts"] = facts_payload
        overview["missing_fields"] = missing_fields
    structure["overview"] = overview
    quality = dict(structure.get("quality") or {})
    quality["overview_extract"] = "llm"
    quality["overview_model"] = resolved.model_id
    quality["overview_chunks"] = len(chunks)
    quality["overview_chunks_ok"] = succeeded_chunks
    quality["overview_region_chars"] = len(region)
    structure["quality"] = quality
    return structure
