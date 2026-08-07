"""从招文 Markdown 用 LLM 抽取评分项 / 否决项（可选增强）。

启发式抽不到评分时调用；失败不阻断解析主路径，由人工补录兜底。
测试默认 mock openai_compat.chat，禁止实调付费接口。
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
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user

logger = logging.getLogger(__name__)

# 轻量档不跑 LLM；高质量档用更大窗口并优先定位「评分」章节
_MD_LIMIT_LIGHT = 20000
_MD_LIMIT_QUALITY = 80000
_SCORE_ANCHORS = ("评分标准", "评标办法", "综合评分", "评分细则", "评标标准")


def _markdown_window_for_scores(markdown_text: str, limit: int) -> str:
    """为评分抽取取窗口：优先含评分章节的片段，否则头尾拼接。"""
    text = markdown_text or ""
    if len(text) <= limit:
        return text
    for key in _SCORE_ANCHORS:
        i = text.find(key)
        if i < 0:
            continue
        start = max(0, i - limit // 5)
        end = min(len(text), start + limit)
        if end - start < limit:
            start = max(0, end - limit)
        chunk = text[start:end]
        prefix = "…（前文已截断）\n" if start > 0 else ""
        suffix = "\n…（后文已截断）" if end < len(text) else ""
        return f"{prefix}{chunk}{suffix}"
    half = limit // 2
    return f"{text[:half]}\n…（中间已省略）\n{text[-half:]}"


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

    limit = _MD_LIMIT_QUALITY if quality_tier == "quality" else _MD_LIMIT_LIGHT
    excerpt = _markdown_window_for_scores(markdown_text, limit)

    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是招投标文件结构化助手。仅输出 JSON 对象，不要 Markdown 说明。"
                '字段：scores（数组）、veto（数组）。'
                "每项含 name（必填）、points（数字或 null）、detail（细则原文摘要）、"
                "confidence（0-1 小数）。"
                "只抽取技术/商务评分办法中的评分项与否决/废标条款；找不到则对应数组为空。"
            ),
        ),
        ChatMessage(
            role="user",
            content=f"请从以下招文 Markdown 抽取评分项与否决项：\n\n{excerpt}",
        ),
    ]

    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
        )
        payload = _extract_json_object(llm_out.content)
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
            operation="extract_scores",
            status="failed",
            error_code="llm_error",
        )
        logger.warning("LLM 评分抽取失败：%s", exc.message)
        return structure
    except Exception:
        logger.exception("LLM 评分抽取异常")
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
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
    )

    scores = normalize_score_items(payload.get("scores") or [], default_source="llm")
    veto = normalize_score_items(payload.get("veto") or [], default_source="llm")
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
    structure["quality"] = quality
    return structure
