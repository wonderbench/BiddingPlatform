"""已有目录：粘贴文本 → 规范化目录行（对齐小晓 F_FORMAT_MK_DIR）。

先启发式清洗；可选 LLM 整理。供「提取已有目录」弹层调用。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.parse.enums import ParseModelTier
from app.domains.parse.llm_call import parse_llm_json, record_parse_usage
from app.domains.parse.llm_schemas import TocFormatLlmOutput
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts.parse import render_toc_format

logger = logging.getLogger(__name__)

_PAGE_TAIL_RE = re.compile(r"(?:\s{2,}|\t+)\d+\s*$")
_BULLET_RE = re.compile(
    r"^(?:[-*•●○]\s+|(?:[一二三四五六七八九十百千]+|[（(]?[0-9]+[)）]?|[A-Za-z])[、．.]\s*)"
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
        titles, llm_out, rendered, vstat = _chat_format(
            resolved=resolved, text=raw[:24000]
        )
        record_parse_usage(
            db,
            user_id=user_id,
            resolved=resolved,
            rendered=rendered,
            llm_out=llm_out,
            operation="format_existing_toc",
            status="succeeded",
            project_id=project_id,
            validation_status=vstat,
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
        rendered = render_toc_format(toc_text=raw[:24000])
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
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            requested_max_tokens=rendered.max_tokens,
            validation_status="failed",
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


def _chat_format(*, resolved: Any, text: str) -> tuple[list[str], LlmResult, Any, str]:
    rendered = render_toc_format(toc_text=text)
    dto, llm_out, _, vstat = parse_llm_json(
        resolved=resolved,
        rendered=rendered,
        model=TocFormatLlmOutput,
        kind="目录",
        timeout_sec=60.0,
    )
    # 对外仍是带缩进的字符串列表，兼容「提取已有目录」弹层
    out: list[str] = []
    seen: set[str] = set()
    for item in dto.toc:
        title = item.title.strip()
        if not title:
            continue
        key = title
        if key in seen:
            continue
        seen.add(key)
        indent = "  " * max(0, item.level - 1)
        out.append(f"{indent}{title}" if indent else title)
    return out[:80], llm_out, rendered, vstat
