"""从招文 Markdown 用 LLM 抽取评分项 / 否决项（可选增强）。

高质量档：先定位「评分/评标」章节，再按块分段喂模型并合并去重。
失败不阻断解析主路径。测试默认 mock openai_compat.chat，禁止实调付费接口。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.parse.score_items import normalize_score_items
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user

logger = logging.getLogger(__name__)

# 单段喂模上限；超长评分章拆多段。light 档整段跳过 LLM。
_CHUNK_LIMIT = 28000
_CHUNK_OVERLAP = 600
_MAX_CHUNKS = 12
_SCORE_ANCHORS = ("评分标准", "评标办法", "综合评分", "评分细则", "评标标准")
# 优先 ATX 真标题（避免命中文首总目录里的「评分标准」）
_ATX_SCORE_RE = re.compile(
    r"(?m)^(#{1,3})\s+"
    r"(?:\*\*|<strong>)?"
    r"(?P<title>[^\n]{0,80}?(?:评分标准|评标办法|综合评分|评分细则|评标标准)[^\n]*)"
)
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
_ATTACH_END_RE = re.compile(
    r"(?m)^(?:\*\*)?\s*附件\s*[0-9一二三四五六七八九十]+"
    r"|^#{1,3}\s+(?:\*\*)?附件"
)
_TRUNC_NOISE_RE = re.compile(
    r"[…\.]{0,3}\s*（?原文截断[^）\n]{0,40}）?|原文截断未显示"
)

_SYSTEM_PROMPT = (
    "你是招投标文件结构化助手。仅输出 JSON 对象，不要 Markdown 说明。"
    '字段：scores（数组）、veto（数组）。'
    "每项含 name（必填）、points（数字或 null）、detail（细则原文摘要）、"
    "confidence（0-1 小数）。"
    "只抽取技术/商务评分办法中的评分项与否决/废标条款；找不到则对应数组为空。"
    "detail 须据摘录如实抄录分档；招文未出现的内容不得臆造，"
    "禁止写「原文截断」「原文截断未显示」「未见后续分档」等占位语。"
)


def _markdown_window_for_scores(markdown_text: str, limit: int) -> str:
    """兼容旧测试：单窗回退。正式路径请用 _score_region_text。"""
    region = _score_region_text(markdown_text)
    if len(region) <= limit:
        return region
    return region[:limit] + "\n…（后文已截断）"


def _score_region_text(markdown_text: str) -> str:
    """截取评分相关正文：ATX 评分章优先，止于下一章或附件。"""
    text = markdown_text or ""
    if not text.strip():
        return ""

    start: int | None = None
    atx_hits = list(_ATX_SCORE_RE.finditer(text))
    if atx_hits:
        # 含「第X章」的标题优先；否则取最后一次 ATX（避开文首短目录误伤时仍偏正文）
        chosen = atx_hits[-1]
        for m in atx_hits:
            title = m.group("title") or ""
            if re.search(r"第[一二三四五六七八九十百千零〇两\d]+[章节篇]", title):
                chosen = m
                break
        start = chosen.start()
    else:
        # 无 ATX：取靠后的锚点，跳过文首目录区
        positions: list[int] = []
        for key in _SCORE_ANCHORS:
            cursor = 0
            while True:
                i = text.find(key, cursor)
                if i < 0:
                    break
                positions.append(i)
                cursor = i + len(key)
        if positions:
            floor = min(len(text) // 10, 8000)
            late = [p for p in positions if p >= floor]
            start = (late[0] if late else positions[-1])
            # 尽量提到行首
            nl = text.rfind("\n", max(0, start - 120), start)
            if nl >= 0:
                start = nl + 1

    if start is None:
        # 完全无锚点：头尾拼接留给调用方截块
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
    end = start + 1 + min(end_rel_candidates) if end_rel_candidates else len(text)
    # 防御：结束点不能早于标题后一小段
    if end <= start + 80:
        end = len(text)
    return text[start:end]


def _iter_score_chunks(
    region: str,
    *,
    limit: int = _CHUNK_LIMIT,
    overlap: int = _CHUNK_OVERLAP,
    max_chunks: int = _MAX_CHUNKS,
) -> list[str]:
    """将评分区域切成有重叠的多段；尾部尽量贴齐章末。"""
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

    # 触及段数上限时，最后一段改为贴尾，避免章末否决项丢失
    if chunks and i < len(text):
        tail = text[max(0, len(text) - limit) :]
        chunks[-1] = ("…（接上段）\n" + tail) if len(text) > limit else tail
    return chunks


def _norm_item_key(name: str) -> str:
    s = re.sub(r"\s+", "", (name or "").strip().lower())
    return re.sub(r"[：:、．.\-—_（）()【】\[\]]", "", s)


def _detail_quality(detail: str) -> tuple[int, int]:
    """(是否含截断噪声取反, 长度) —— 越大越好。"""
    d = detail or ""
    clean = 0 if _TRUNC_NOISE_RE.search(d) else 1
    return clean, len(d)


def merge_score_item_lists(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按名称合并多段抽取结果；优先无截断噪声、细则更长的条目。"""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for items in lists:
        for item in items:
            key = _norm_item_key(str(item.get("name") or ""))
            if not key:
                continue
            if key not in merged:
                merged[key] = item
                order.append(key)
                continue
            old = merged[key]
            if _detail_quality(str(item.get("detail") or "")) > _detail_quality(
                str(old.get("detail") or "")
            ):
                keep_id = old.get("id")
                neu = dict(item)
                if keep_id:
                    neu["id"] = keep_id
                merged[key] = neu
    return [merged[k] for k in order]


def _scrub_truncation_noise(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        detail = str(item.get("detail") or "")
        cleaned = _TRUNC_NOISE_RE.sub("", detail).strip()
        cleaned = re.sub(r"[…\.]{2,}\s*$", "", cleaned).strip()
        neu = dict(item)
        neu["detail"] = cleaned or detail
        out.append(neu)
    return out


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LlmError("模型未返回可解析的评分 JSON 对象")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LlmError("评分 JSON 解析失败") from exc
    if not isinstance(data, dict):
        raise LlmError("评分 JSON 应为对象")
    return data


def _chat_extract_chunk(
    *,
    resolved: Any,
    excerpt: str,
    chunk_index: int,
    chunk_total: int,
) -> tuple[list[Any], list[Any], LlmResult]:
    head = (
        f"以下为招文评分相关摘录（第 {chunk_index}/{chunk_total} 段）。"
        "请只根据本段抽取评分项与否决项；本段没有的不要编造。\n\n"
    )
    messages = [
        ChatMessage(role="system", content=_SYSTEM_PROMPT),
        ChatMessage(role="user", content=f"{head}{excerpt}"),
    ]
    llm_out = openai_compat.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
    )
    payload = _extract_json_object(llm_out.content)
    return payload.get("scores") or [], payload.get("veto") or [], llm_out


def enrich_structure_with_llm_scores(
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
    """在启发式结果上叠加 LLM 评分/否决抽取。

    - light 档跳过（仅启发式）
    - 已有可用 scores 时跳过
    - 无 user / 无模型配置 / LLM 失败：原样返回
    """
    if quality_tier == "light":
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "skipped_light"
        structure = dict(structure)
        structure["quality"] = quality
        return structure

    existing = normalize_score_items(structure.get("scores") or [])
    if existing:
        return structure
    if not user_id:
        return structure
    if not (markdown_text or "").strip():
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
        logger.info("跳过 LLM 评分抽取：未配置可用模型 user=%s", user_id)
        return structure

    region = _score_region_text(markdown_text)
    chunks = _iter_score_chunks(region)
    if not chunks:
        return structure

    all_scores_raw: list[Any] = []
    all_veto_raw: list[Any] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    succeeded_chunks = 0

    try:
        for idx, chunk in enumerate(chunks, start=1):
            try:
                scores_raw, veto_raw, llm_out = _chat_extract_chunk(
                    resolved=resolved,
                    excerpt=chunk,
                    chunk_index=idx,
                    chunk_total=len(chunks),
                )
            except LlmError as exc:
                logger.warning("评分段 %s/%s 失败：%s", idx, len(chunks), exc.message)
                continue
            all_scores_raw.extend(scores_raw)
            all_veto_raw.extend(veto_raw)
            prompt_tokens += llm_out.usage.prompt_tokens
            completion_tokens += llm_out.usage.completion_tokens
            total_tokens += llm_out.usage.total_tokens
            succeeded_chunks += 1
    except Exception:
        logger.exception("LLM 评分抽取异常")
        if prompt_tokens or completion_tokens or total_tokens or succeeded_chunks:
            actor = db.get(User, user_id)
            record_usage(
                db,
                user_id=user_id,
                username=actor.username if actor else None,
                project_id=project_id,
                job_id=job_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="extract_scores",
                status="failed",
                error_code="unexpected_error",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )
        return structure

    if succeeded_chunks == 0:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="extract_scores",
            status="failed",
            error_code="llm_error",
        )
        return structure

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job_id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="extract_scores",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        status="succeeded",
    )

    scores = merge_score_item_lists(
        normalize_score_items(all_scores_raw, default_source="llm")
    )
    veto = merge_score_item_lists(
        normalize_score_items(all_veto_raw, default_source="llm")
    )
    scores = _scrub_truncation_noise(scores)
    veto = _scrub_truncation_noise(veto)
    for item in scores:
        if item.get("confidence") is None:
            item["confidence"] = 0.7
    for item in veto:
        if item.get("confidence") is None:
            item["confidence"] = 0.7

    structure = dict(structure)
    structure["scores"] = scores
    structure["veto"] = veto
    quality = dict(structure.get("quality") or {})
    quality["score_extract"] = "llm"
    quality["score_count"] = len(scores)
    quality["veto_count"] = len(veto)
    quality["score_chunks"] = len(chunks)
    quality["score_chunks_ok"] = succeeded_chunks
    quality["score_region_chars"] = len(region)
    structure["quality"] = quality
    return structure
