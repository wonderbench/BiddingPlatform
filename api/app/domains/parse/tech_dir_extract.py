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
_OUTLINE_REGION_LIMIT = 2500

# 强锚：技术标目录 / 工作大纲 / 实施方案（优先于「应包括以下内容」泛匹配）
_STRONG_ANCHOR_RE = re.compile(
    r"(?:"
    r"技术标(?:目录|编制|应|需|须)|"
    r"(?:检测|监理|咨询|服务)?工作大纲|"
    r"检测实施方案|"
    r"服务方案(?:应|需|须|编制|目录)|"
    r"技术方案(?:应|需|须|编制|目录)|"
    r"施工组织设计(?:应|需|须|目录|编制)|"
    r"目录(?:模板|格式|要求)|"
    r"编写内容"
    r")"
)
# 弱锚：易误命中合同「报告应包括以下内容」等交付物条款
_WEAK_ANCHOR_RE = re.compile(
    r"应(?:包括|包含|具备)以下(?:内容|章节|目录)"
)
# 弱锚所在行若像交付物/报告要求则丢弃
_WEAK_REJECT_LINE_RE = re.compile(
    r"报告|交付物|成果文件|提交材料|检测结果|试验检测概况"
)
# 抽出的标题噪声
_TITLE_NOISE_RE = re.compile(
    r"授权委托|资格审查|资格证明|符合性|保证金|开标一览|报价明细|法人|"
    r"营业执照|社保|纳税|身份证|封面|基本情况表|声明函|投标函|格式见|"
    r"报告中至少|应包括以下内容|试验检测概况|试验检测结果|试验检测结论"
)

_ATX_HEADING_RE = re.compile(r"(?m)^(#{1,3})\s+(.+)$")
_NEXT_CHAPTER_RE = re.compile(
    r"(?m)^#{1,3}\s+(?:\*\*|<strong>)?第[一二三四五六七八九十百千零〇两\d]+[章节篇]"
)
_NEXT_ATX_RE = re.compile(r"(?m)^#{1,3}\s+")
_LIST_ITEM_RE = re.compile(
    r"^(?:"
    r"[-*•]\s+|"
    r"(?:[一二三四五六七八九十百千]+|[（(]?[0-9]+[)）]?|[A-Za-z])[、．.]\s*"
    r")"
    r"(?P<title>\S.+)$"
)
_PAGE_TAIL_RE = re.compile(r"(?:\s{2,}|\t+)\d+\s*$")
_OUTLINE_HEADING_RE = re.compile(
    r"(?:工作大纲|实施方案|技术标目录|目录要求|目录模板)"
)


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


def _line_at(text: str, pos: int) -> str:
    line_start = text.rfind("\n", 0, pos) + 1
    line_end = text.find("\n", pos)
    if line_end < 0:
        line_end = len(text)
    return text[line_start:line_end]


def _collect_anchor_starts(text: str) -> list[tuple[int, str]]:
    """返回 [(start, kind)]，kind=strong|weak；强锚优先由调用方选用。"""
    raw = text or ""
    strong: list[int] = []
    weak: list[int] = []
    for m in _STRONG_ANCHOR_RE.finditer(raw):
        strong.append(m.start())
    for m in _WEAK_ANCHOR_RE.finditer(raw):
        line = _line_at(raw, m.start())
        # 合同「试验检测报告中至少应包括以下内容」等交付物条款
        if _WEAK_REJECT_LINE_RE.search(line):
            continue
        # 已被强锚覆盖的同行不再作弱命中
        if _STRONG_ANCHOR_RE.search(line):
            continue
        weak.append(m.start())
    out: list[tuple[int, str]] = [(p, "strong") for p in strong]
    out.extend((p, "weak") for p in weak)
    out.sort(key=lambda x: x[0])
    return out


def _pick_anchor_start(text: str) -> tuple[int, str] | None:
    hits = _collect_anchor_starts(text)
    if not hits:
        return None
    strong_positions = [p for p, k in hits if k == "strong"]
    # 优先「## 检测工作大纲」类真标题（取最后一次，避开目录/评分表引用）
    atx_outline = [
        p
        for p in strong_positions
        if _ATX_HEADING_RE.match(_line_at(text, p).strip())
        and _OUTLINE_HEADING_RE.search(_line_at(text, p))
    ]
    if atx_outline:
        return atx_outline[-1], "strong"
    outline_lines = [
        p for p in strong_positions if _OUTLINE_HEADING_RE.search(_line_at(text, p))
    ]
    if outline_lines:
        return outline_lines[-1], "strong"

    floor = min(len(text) // 15, 6000)
    strong_late = [p for p in strong_positions if p >= floor]
    if strong_late:
        return strong_late[0], "strong"
    if strong_positions:
        return strong_positions[-1], "strong"

    weak_late = [p for p, k in hits if k == "weak" and p >= floor]
    if weak_late:
        return weak_late[0], "weak"
    weak_all = [p for p, k in hits if k == "weak"]
    if weak_all:
        return weak_all[-1], "weak"
    return None


def _tech_dir_region_text(markdown_text: str) -> str:
    text = markdown_text or ""
    picked = _pick_anchor_start(text)
    if picked is None:
        return ""
    start, kind = picked
    nl = text.rfind("\n", max(0, start - 160), start)
    if nl >= 0:
        start = nl + 1

    rest = text[start:]
    end_rel = len(rest)
    m_next = _NEXT_CHAPTER_RE.search(rest, 80)
    if m_next:
        end_rel = min(end_rel, m_next.start())

    head_line = rest.split("\n", 1)[0]
    # 工作大纲 / 实施方案：短窗 + 下一 ATX 即停，避免吞进表格与承诺函
    if kind == "strong" and _OUTLINE_HEADING_RE.search(head_line):
        m_atx = _NEXT_ATX_RE.search(rest, len(head_line) + 1)
        if m_atx:
            end_rel = min(end_rel, m_atx.start())
        end_rel = min(end_rel, _OUTLINE_REGION_LIMIT)
    else:
        end_rel = min(end_rel, _CHUNK_LIMIT)
    return rest[:end_rel]


def _titles_from_region(region: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in region.splitlines():
        line = _clean_line(raw)
        if not line or len(line) < 2:
            continue
        # 跳过锚点自身长句 / 大纲标题行
        if (
            _STRONG_ANCHOR_RE.search(line) or _WEAK_ANCHOR_RE.search(line)
        ) and len(line) > 40:
            continue
        if _OUTLINE_HEADING_RE.search(line) and len(line) <= 40:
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
        if _TITLE_NOISE_RE.search(title):
            continue
        # 句末冒号的引导语（非章名）
        if title.endswith(("：", ":")) and len(title) > 16:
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
