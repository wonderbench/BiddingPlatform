"""技术标目录模板要求抽取（对齐小晓 techRequireDir / F_OBTAIN_DIR_REQS_TECH）。

与招文总目录 overview.toc 分离：本模块产出 overview.tech_dir。
启发式优先；quality 档可叠加 LLM。失败不阻断主路径。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.domains.parse.llm_call import parse_llm_json, record_parse_usage
from app.domains.parse.llm_schemas import TechDirLlmOutput
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts.parse import render_tech_dir_extract

logger = logging.getLogger(__name__)

_CHUNK_LIMIT = 20000

# 定位「应编目录/技术标组成」类段落（非招文总目录、非投标文件组成清单）
_ANCHOR_RE = re.compile(
    r"(?:"
    r"技术标(?:目录|编制|应|需|须)|"
    r"服务方案(?:应|需|须|编制|目录)|"
    r"技术方案(?:应|需|须|编制|目录)|"
    r"施工组织设计(?:应|需|须)|"
    r"目录(?:模板|格式|要求)|"
    r"编写内容|"
    r"应(?:包括|包含|具备)以下(?:内容|章节|目录)"
    r")"
)

_ATX_HEADING_RE = re.compile(r"(?m)^(#{1,3})\s+(.+)$")
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
_LIST_ITEM_RE = re.compile(
    r"^(?:"
    r"[-*•]\s+|"
    r"(?:[一二三四五六七八九十百千]+|[（(]?[0-9]+[)）]?|[A-Za-z])[、．.]\s*"
    r")"
    r"(?P<title>\S.+)$"
)
_PAGE_TAIL_RE = re.compile(r"(?:\s{2,}|\t+)\d+\s*$")


def extract_tech_dir_heuristic(markdown_text: str) -> tuple[list[str], dict[str, Any]]:
    """启发式：锚定相关段落后抽取列表标题。"""
    text = markdown_text or ""
    meta: dict[str, Any] = {"tech_dir_source": "empty"}
    if not text.strip():
        return [], meta

    region = _tech_dir_region_text(text)
    meta["tech_dir_region_chars"] = len(region)
    if not region.strip():
        return [], meta

    titles = _titles_from_region(region)
    if titles:
        meta["tech_dir_source"] = "heuristic"
        meta["tech_dir_count"] = len(titles)
        return titles, meta
    meta["tech_dir_source"] = "region_no_items"
    return [], meta


def enrich_structure_with_llm_tech_dir(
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
    """quality 档：启发式为空时用 LLM 补抽 tech_dir。"""
    structure = dict(structure)
    overview = dict(structure.get("overview") or {})
    quality = dict(structure.get("quality") or {})
    existing = _as_str_list(overview.get("tech_dir"))

    if quality_tier == "light":
        quality["tech_dir_extract"] = "skipped_light"
        structure["quality"] = quality
        return structure

    if existing:
        quality["tech_dir_extract"] = "heuristic_ok"
        structure["quality"] = quality
        return structure

    if not user_id or not (markdown_text or "").strip():
        quality["tech_dir_extract"] = "skipped_no_input"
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
        logger.info("跳过 LLM 技术标目录要求抽取：未配置模型 user=%s", user_id)
        quality["tech_dir_extract"] = "skipped_no_model"
        structure["quality"] = quality
        return structure

    region = _tech_dir_region_text(markdown_text)
    if not region.strip():
        # 无锚点时取文前段尝试（部分招文把要求写在须知前部）
        region = markdown_text[:_CHUNK_LIMIT]
    excerpt = region[:_CHUNK_LIMIT]

    try:
        titles, llm_out, rendered, vstat = _chat_tech_dir(
            resolved=resolved, excerpt=excerpt
        )
    except LlmError as exc:
        logger.info("技术标目录要求 LLM 失败: %s", exc)
        from app.domains.admin.logging import record_usage
        from app.domains.auth.models import User

        actor = db.get(User, user_id) if user_id else None
        rendered = render_tech_dir_extract(tech_dir_excerpt=excerpt)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="extract_tech_dir",
            status="failed",
            error_code="llm_error",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            requested_max_tokens=rendered.max_tokens,
            validation_status="failed",
        )
        quality["tech_dir_extract"] = "failed"
        structure["quality"] = quality
        return structure

    record_parse_usage(
        db,
        user_id=user_id,
        resolved=resolved,
        rendered=rendered,
        llm_out=llm_out,
        operation="extract_tech_dir",
        status="succeeded",
        job_id=job_id,
        project_id=project_id,
        validation_status=vstat,
    )

    if titles:
        overview["tech_dir"] = titles
        overview["tech_dir_source"] = "llm"
        quality["tech_dir_extract"] = "llm"
        quality["tech_dir_count"] = len(titles)
        quality["tech_dir_model"] = resolved.model_id
    else:
        quality["tech_dir_extract"] = "llm_empty"

    structure["overview"] = overview
    structure["quality"] = quality
    return structure


def _tech_dir_region_text(markdown_text: str) -> str:
    text = markdown_text or ""
    hits = list(_ANCHOR_RE.finditer(text))
    if not hits:
        return ""
    # 偏后的锚点优先（避开封面/总目录里的「目录」字样）
    floor = min(len(text) // 15, 6000)
    late = [m for m in hits if m.start() >= floor]
    chosen = late[0] if late else hits[-1]
    start = chosen.start()
    nl = text.rfind("\n", max(0, start - 160), start)
    if nl >= 0:
        start = nl + 1

    rest = text[start:]
    end_rel = len(rest)
    m_next = _NEXT_CHAPTER_RE.search(rest, 80)
    if m_next:
        end_rel = min(end_rel, m_next.start())
    # 截断到合理窗口，避免吞进整份附件
    end_rel = min(end_rel, _CHUNK_LIMIT)
    return rest[:end_rel]


def _titles_from_region(region: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in region.splitlines():
        line = _clean_line(raw)
        if not line or len(line) < 2:
            continue
        # 跳过锚点自身长句
        if _ANCHOR_RE.search(line) and len(line) > 40:
            continue
        title = None
        m = _LIST_ITEM_RE.match(line)
        if m:
            title = _clean_line(m.group("title"))
        elif _ATX_HEADING_RE.match(raw.strip()):
            # ATX 小节可能是格式名，不当作目录模板
            continue
        if not title or len(title) < 2 or len(title) > 80:
            continue
        if title in seen:
            continue
        # 过滤商务/资格类噪声
        if re.search(
            r"授权委托|资格审查|资格证明|符合性|保证金|开标一览|报价明细|法人|"
            r"营业执照|社保|纳税|身份证|封面|基本情况表|声明函|投标函|格式见",
            title,
        ):
            continue
        seen.add(title)
        out.append(title)
        if len(out) >= 40:
            break
    return out


def _clean_line(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r"</?strong>", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\*\*", "", s)
    s = re.sub(r"</?[^>]+>", "", s)
    s = _PAGE_TAIL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _as_str_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for x in raw:
        s = str(x).strip()
        if s:
            out.append(s)
    return out


def _chat_tech_dir(
    *, resolved: Any, excerpt: str
) -> tuple[list[str], LlmResult, Any, str]:
    rendered = render_tech_dir_extract(tech_dir_excerpt=excerpt)
    dto, llm_out, _, vstat = parse_llm_json(
        resolved=resolved,
        rendered=rendered,
        model=TechDirLlmOutput,
        kind="技术标目录",
        timeout_sec=60.0,
    )
    # 对外仍是字符串列表（下游目录依据 / UI）
    seen: set[str] = set()
    out: list[str] = []
    for item in dto.tech_dir:
        title = item.title.strip()
        if not title or title in seen:
            continue
        seen.add(title)
        out.append(title)
    return out[:40], llm_out, rendered, vstat
