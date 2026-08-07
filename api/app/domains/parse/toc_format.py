"""已有目录：粘贴文本 → 规范化目录行（对齐小晓 F_FORMAT_MK_DIR）。

先启发式清洗；可选 LLM 整理。供「提取已有目录」弹层调用。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.parse.enums import ParseModelTier
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user
from app.domains.settings_ai.repository import SettingsAiRepository

logger = logging.getLogger(__name__)

_PAGE_TAIL_RE = re.compile(r"(?:\s{2,}|\t+)\d+\s*$")
_BULLET_RE = re.compile(
    r"^(?:[-*•●○]\s+|(?:[一二三四五六七八九十百千]+|[（(]?[0-9]+[)）]?|[A-Za-z])[、．.]\s*)"
)

_SYSTEM_PROMPT = (
    "你是招投标写标助手。用户粘贴了一段「已有技术标目录」原文（可能含页码、杂讯、表格残片）。"
    "请整理为清晰的方案目录，每行一个章节标题，可保留缩进表示层级（两空格一级）。"
    "只输出 JSON：{\"toc\":[\"第一章 …\",\"  第一节 …\",...]}。"
    "不要编造粘贴文本中没有的章节；不要代码围栏，不要前言。"
)


def format_existing_toc_heuristic(text: str) -> list[str]:
    """零成本清洗：去页码、空行、过短噪声；粗保层级缩进。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        lead = len(raw) - len(raw.lstrip(" \t"))
        line = _clean_line(raw)
        if not line or len(line) < 2 or len(line) > 120:
            continue
        indent = ""
        if lead >= 2 or _looks_section(line):
            indent = "  "
        key = line.strip()
        if key in seen:
            continue
        seen.add(key)
        out.append(f"{indent}{line}" if indent else line)
        if len(out) >= 80:
            break
    return out


def format_existing_toc(
    db: Session,
    *,
    user_id: str,
    text: str,
    model_tier: ParseModelTier | str | None = ParseModelTier.STANDARD,
    project_id: str | None = None,
) -> dict[str, Any]:
    """智能提取已有目录：优先 LLM，失败回退启发式。"""
    raw = (text or "").strip()
    if not raw:
        return {"toc": [], "markdown": "", "source": "empty"}

    heuristic = format_existing_toc_heuristic(raw)
    from app.domains.parse.service import resolve_parse_model_selection

    model_ref, resolve_meta = resolve_parse_model_selection(db, user_id, model_tier)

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
        md = "\n".join(heuristic)
        return {
            "toc": heuristic,
            "markdown": md,
            "source": "heuristic",
            "model_resolve": resolve_meta,
            "note": "未配置可用模型，已用本地清洗",
        }

    actor = db.get(User, user_id)
    try:
        titles, llm_out = _chat_format(resolved=resolved, text=raw[:24000])
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=None,
            provider=resolved.model_ref,
            model=resolved.model_id,
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            operation="format_existing_toc",
            status="succeeded",
        )
        if titles:
            return {
                "toc": titles,
                "markdown": "\n".join(titles),
                "source": "llm",
                "model_id": resolved.model_id,
                "model_resolve": resolve_meta,
            }
    except LlmError as exc:
        logger.info("已有目录智能提取 LLM 失败，回退启发式: %s", exc)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=None,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="format_existing_toc",
            status="failed",
            error_code="llm_error",
        )

    return {
        "toc": heuristic,
        "markdown": "\n".join(heuristic),
        "source": "heuristic_fallback",
        "model_resolve": resolve_meta,
    }


def _looks_section(title: str) -> bool:
    return bool(re.match(r"^(?:第[一二三四五六七八九十百千零〇两\d]+节|[（(]?\d+[)）]?[、．.])", title))


def _clean_line(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r"</?strong>", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\*\*", "", s)
    s = re.sub(r"</?[^>]+>", "", s)
    s = _PAGE_TAIL_RE.sub("", s)
    s = _BULLET_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _chat_format(*, resolved: Any, text: str) -> tuple[list[str], LlmResult]:
    messages = [
        ChatMessage(role="system", content=_SYSTEM_PROMPT),
        ChatMessage(role="user", content=text),
    ]
    llm_out = openai_compat.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
    )
    payload = _extract_json_object(llm_out.content)
    raw_list = payload.get("toc")
    if not isinstance(raw_list, list):
        raise LlmError("目录 JSON 缺少 toc 数组")
    out: list[str] = []
    seen: set[str] = set()
    for x in raw_list:
        s = str(x).rstrip()
        if not s.strip():
            continue
        key = s.strip()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out[:80], llm_out


def _extract_json_object(content: str) -> dict[str, Any]:
    cleaned = (content or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LlmError("目录 JSON 缺失")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LlmError("目录 JSON 解析失败") from exc
    if not isinstance(data, dict):
        raise LlmError("目录 JSON 应为对象")
    return data
