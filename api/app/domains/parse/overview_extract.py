"""quality 档：用 LLM 将招文整理为可写标的工程概况。

高质量：先定位「采购需求/招标书」等章节，超长则分窗精读再合并。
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
from app.integrations.llm.base import ChatMessage, LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user

logger = logging.getLogger(__name__)

# 单段喂模上限；超长概况章拆多段后合并。light 档整段跳过 LLM。
_CHUNK_LIMIT = 24000
_CHUNK_OVERLAP = 600
_MAX_CHUNKS = 8
_OVERVIEW_ANCHORS = (
    "采购需求",
    "招标书",
    "技术要求",
    "工程概况",
    "项目概况",
    "服务需求",
    "项目基本情况",
)
# 优先 ATX 真标题（避开文首总目录里的「招标书」等条目）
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

_OUTLINE_HINT = (
    "# 工程概况\n"
    "## 一、项目概况\n"
    "## 二、工程（或服务）范围\n"
    "## 三、技术与质量要求\n"
    "## 四、其他要求\n"
)

_SINGLE_SYSTEM_PROMPT = (
    "你是招投标写标助手。根据招文片段整理「工程概况」正文，供技术方案撰写使用。"
    "只输出 Markdown 正文，不要代码围栏，不要前言。"
    "必须使用以下一级标题结构（可按实际删减空节，但勿改标题用词）：\n"
    f"{_OUTLINE_HINT}"
    "项目概况需含：项目名称、编号、采购单位、地点/标段、规模、用途、工期、预算（有则写）。"
    "不要复制封面、前附表整表、总目录页码；不要编造招文未出现的事实。"
)

_CHUNK_NOTES_SYSTEM = (
    "你是招投标写标助手。根据本段招文摘录，提取与工程/服务概况相关的要点，"
    "以 Markdown 无序列表输出（每条一行）。"
    "关注：项目名称与编号、采购单位、地点/标段、规模用途、工期预算、"
    "服务或工程范围、技术与质量要求、其他约束。"
    "不要复制封面/目录；本段没有的不要编造；不要输出固定大纲标题。"
)

_MERGE_SYSTEM_PROMPT = (
    "你是招投标写标助手。将多段「概况要点」合并为完整「工程概况」正文。"
    "只输出 Markdown 正文，不要代码围栏，不要前言。"
    "必须使用以下标题结构（可按实际删减空节，但勿改标题用词）：\n"
    f"{_OUTLINE_HINT}"
    "去重合并要点；不要编造招文未出现的事实。"
)


def _overview_region_text(markdown_text: str) -> str:
    """截取概况相关正文：ATX 招标书/采购需求等优先，止于下一章、附件或评分章。"""
    text = markdown_text or ""
    if not text.strip():
        return ""

    start: int | None = None
    atx_hits = list(_ATX_OVERVIEW_RE.finditer(text))
    if atx_hits:
        # 含「第X章」的标题优先（黄埭样例：第四章招标书）
        chosen = atx_hits[-1]
        for m in atx_hits:
            title = m.group("title") or ""
            if re.search(r"第[一二三四五六七八九十百千零〇两\d]+[章节篇]", title):
                chosen = m
                break
        start = chosen.start()
    else:
        positions: list[int] = []
        for key in _OVERVIEW_ANCHORS:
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
            start = late[0] if late else positions[-1]
            nl = text.rfind("\n", max(0, start - 120), start)
            if nl >= 0:
                start = nl + 1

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
    # 防御：结束点须越过当前标题行（避免同标题误匹配）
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


def _strip_fence(text: str) -> str:
    summary = (text or "").strip()
    summary = re.sub(r"^```(?:markdown)?\s*", "", summary)
    summary = re.sub(r"\s*```$", "", summary).strip()
    return summary


def _chat_single_overview(*, resolved: Any, title: str, excerpt: str) -> LlmResult:
    messages = [
        ChatMessage(role="system", content=_SINGLE_SYSTEM_PROMPT),
        ChatMessage(
            role="user",
            content=f"方案名称参考：{title or '（未知）'}\n\n招文 Markdown 摘录：\n\n{excerpt}",
        ),
    ]
    return openai_compat.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
    )


def _chat_chunk_notes(
    *,
    resolved: Any,
    excerpt: str,
    chunk_index: int,
    chunk_total: int,
) -> LlmResult:
    head = (
        f"以下为招文概况相关摘录（第 {chunk_index}/{chunk_total} 段）。"
        "请只根据本段提取要点列表。\n\n"
    )
    messages = [
        ChatMessage(role="system", content=_CHUNK_NOTES_SYSTEM),
        ChatMessage(role="user", content=f"{head}{excerpt}"),
    ]
    return openai_compat.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
    )


def _chat_merge_notes(*, resolved: Any, title: str, notes_blocks: list[str]) -> LlmResult:
    joined = "\n\n---\n\n".join(
        f"【要点段 {i}/{len(notes_blocks)}】\n{block}"
        for i, block in enumerate(notes_blocks, start=1)
    )
    messages = [
        ChatMessage(role="system", content=_MERGE_SYSTEM_PROMPT),
        ChatMessage(
            role="user",
            content=(
                f"方案名称参考：{title or '（未知）'}\n\n"
                f"各窗提取的要点：\n\n{joined}"
            ),
        ),
    ]
    return openai_compat.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
    )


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
    region = _overview_region_text(markdown_text)
    chunks = _iter_overview_chunks(region)
    if not chunks:
        return structure

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    succeeded_chunks = 0
    summary = ""

    try:
        if len(chunks) == 1:
            # 区域短：保持单次整理调用
            llm_out = _chat_single_overview(
                resolved=resolved, title=title, excerpt=chunks[0]
            )
            summary = _strip_fence(llm_out.content or "")
            if len(summary) < 80:
                raise LlmError("概况 LLM 输出过短")
            prompt_tokens = llm_out.usage.prompt_tokens
            completion_tokens = llm_out.usage.completion_tokens
            total_tokens = llm_out.usage.total_tokens
            succeeded_chunks = 1
        else:
            # 超长：各窗抽要点，再一次合并为固定大纲
            notes: list[str] = []
            for idx, chunk in enumerate(chunks, start=1):
                try:
                    llm_out = _chat_chunk_notes(
                        resolved=resolved,
                        excerpt=chunk,
                        chunk_index=idx,
                        chunk_total=len(chunks),
                    )
                except LlmError as exc:
                    logger.warning(
                        "概况段 %s/%s 失败：%s", idx, len(chunks), exc.message
                    )
                    continue
                note = _strip_fence(llm_out.content or "")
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

            merge_out = _chat_merge_notes(
                resolved=resolved, title=title, notes_blocks=notes
            )
            summary = _strip_fence(merge_out.content or "")
            if len(summary) < 80:
                raise LlmError("概况合并输出过短")
            prompt_tokens += merge_out.usage.prompt_tokens
            completion_tokens += merge_out.usage.completion_tokens
            total_tokens += merge_out.usage.total_tokens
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
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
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
    quality["overview_chunks"] = len(chunks)
    quality["overview_chunks_ok"] = succeeded_chunks
    quality["overview_region_chars"] = len(region)
    structure["quality"] = quality
    return structure
