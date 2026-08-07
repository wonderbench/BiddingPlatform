"""quality 档：用 LLM 将招文整理为可写标的工程概况。

失败不阻断主路径，保留启发式 summary。测试默认 mock chat，禁止实调。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat
from app.integrations.llm.base import ChatMessage, LlmError
from app.integrations.llm.credentials import resolve_llm_for_user

logger = logging.getLogger(__name__)

_OVERVIEW_LIMIT = 50000
_OVERVIEW_ANCHORS = (
    "项目基本情况",
    "项目概况",
    "采购需求",
    "工程概况",
    "服务需求",
    "技术要求",
    "招标书",
)


def _window_for_overview(markdown_text: str, limit: int = _OVERVIEW_LIMIT) -> str:
    text = markdown_text or ""
    if len(text) <= limit:
        return text
    for key in _OVERVIEW_ANCHORS:
        i = text.find(key)
        if i < 0:
            continue
        start = max(0, i - 800)
        end = min(len(text), start + limit)
        chunk = text[start:end]
        prefix = "…（前文已截断）\n" if start > 0 else ""
        suffix = "\n…（后文已截断）" if end < len(text) else ""
        return f"{prefix}{chunk}{suffix}"
    # 跳过极文首封面：从 8% 处起取窗
    start = min(len(text) // 12, 8000)
    end = min(len(text), start + limit)
    return text[start:end]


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
    excerpt = _window_for_overview(markdown_text)

    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是招投标写标助手。根据招文片段整理「工程概况」正文，供技术方案撰写使用。"
                "只输出 Markdown 正文，不要代码围栏，不要前言。"
                "必须使用以下一级标题结构（可按实际删减空节，但勿改标题用词）：\n"
                "# 工程概况\n"
                "## 一、项目概况\n"
                "## 二、工程（或服务）范围\n"
                "## 三、技术与质量要求\n"
                "## 四、其他要求\n"
                "项目概况需含：项目名称、编号、采购单位、地点/标段、规模、用途、工期、预算（有则写）。"
                "不要复制封面、前附表整表、总目录页码；不要编造招文未出现的事实。"
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"方案名称参考：{title or '（未知）'}\n\n"
                f"招文 Markdown 摘录：\n\n{excerpt}"
            ),
        ),
    ]

    try:
        llm_out = openai_compat.chat(
            messages=messages,
            model=resolved.model_id,
            base_url=resolved.base_url,
            api_key=resolved.api_key,
        )
        summary = (llm_out.content or "").strip()
        summary = re.sub(r"^```(?:markdown)?\s*", "", summary)
        summary = re.sub(r"\s*```$", "", summary).strip()
        if len(summary) < 80:
            raise LlmError("概况 LLM 输出过短")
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
        )
        logger.warning("概况 LLM 失败，保留启发式：%s", exc.message)
        return structure
    except Exception:
        logger.exception("概况 LLM 异常，保留启发式")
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
        operation="extract_overview",
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        status="succeeded",
    )

    structure = dict(structure)
    overview = dict(overview)
    overview["summary"] = summary
    overview["summary_source"] = "llm"
    structure["overview"] = overview
    quality = dict(structure.get("quality") or {})
    quality["overview_extract"] = "llm"
    quality["overview_model"] = resolved.model_id
    structure["quality"] = quality
    return structure
