"""从招文 Markdown 用 LLM 抽取评分项 / 否决项（可选增强）。

高质量档：先定位「评分/评标」章节，再按块分段喂模型并合并去重。
失败不阻断解析主路径。测试默认 mock openai_compat.chat，禁止实调付费接口。
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.parse.llm_call import parse_llm_json, record_parse_usage
from app.domains.parse.llm_schemas import ScoreExtractLlmOutput
from app.domains.parse.region_locate import (
    is_cross_ref_title,
    pick_atx_start,
    pick_plain_anchor_start,
)
from app.domains.parse.score_items import normalize_score_items
from app.domains.parse.score_table import (
    classify_score_row,
    extract_prose_score_items,
    merge_prose_with_table_details,
    parse_score_tables,
    polish_score_rows_from_markdown,
    prose_items_look_complete,
)
from app.domains.parse.veto_extract import extract_veto_rules, merge_veto_lists
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import openai_compat  # noqa: F401 — 测试 monkeypatch 入口
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.parse import render_score_extract, score_max_tokens_for_excerpt

logger = logging.getLogger(__name__)

# 单段喂模上限；超长评分章拆多段。light 档整段跳过 LLM。
_CHUNK_LIMIT = 28000
_CHUNK_OVERLAP = 600
_MAX_CHUNKS = 12
# 「详细评审」常见于政府采购综合评分表标题
_SCORE_ANCHORS = (
    "评分标准",
    "评标办法",
    "综合评分",
    "评分细则",
    "评标标准",
    "详细评审",
)
# 优先 ATX 真标题（避免命中文首总目录里的「评分标准」）
_ATX_SCORE_RE = re.compile(
    r"(?m)^(#{1,3})\s+"
    r"(?:\*\*|<strong>)?"
    r"(?P<title>[^\n]{0,80}?(?:评分标准|评标办法|综合评分|评分细则|评标标准|详细评审)[^\n]*)"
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


def _markdown_window_for_scores(markdown_text: str, limit: int) -> str:
    """兼容旧测试：单窗回退。正式路径请用 _score_region_text。"""
    region = _score_region_text(markdown_text)
    if len(region) <= limit:
        return region
    return region[:limit] + "\n…（后文已截断）"


def _slice_from_start(text: str, start: int) -> str:
    """从锚点切到下一真章或附件。"""
    rest = text[start + 1 :]
    end_rel_candidates: list[int] = []
    m_ch = _NEXT_CHAPTER_RE.search(rest)
    if m_ch:
        end_rel_candidates.append(m_ch.start())
    m_att = _ATTACH_END_RE.search(rest)
    if m_att:
        end_rel_candidates.append(m_att.start())
    end = start + 1 + min(end_rel_candidates) if end_rel_candidates else len(text)
    if end <= start + 80:
        end = len(text)
    return text[start:end]


def _trim_score_body(body: str) -> str:
    """评分章正文止于附件/下一真章，避免夹带清单表。"""
    if not body or len(body) < 2:
        return body or ""
    rest = body[1:]
    end_rel: list[int] = []
    m_ch = _NEXT_CHAPTER_RE.search(rest)
    if m_ch:
        end_rel.append(m_ch.start())
    m_att = _ATTACH_END_RE.search(rest)
    if m_att:
        end_rel.append(m_att.start())
    if not end_rel:
        return body
    cut = 1 + min(end_rel)
    return body if cut <= 80 else body[:cut]


def _score_candidate_regions(markdown_text: str) -> list[str]:
    """收集多个评分候选区（表密度 + 锚词），避免只吃末个 ATX。

    优先章节地图 score 角色；再扫全部 ATX/纯文本锚，按内容信号排序。
    """
    text = markdown_text or ""
    if not text.strip():
        return []

    candidates: list[tuple[int, str]] = []
    seen_starts: set[int] = set()

    # 章节地图：评标/评分角色章（章内仍裁附件）
    try:
        from app.domains.parse.chapter_map import chapters_by_role, build_chapter_map

        cmap = build_chapter_map(text)
        for ch in chapters_by_role(cmap, "score"):
            body = _trim_score_body((ch.get("text") or "").strip())
            if len(body) < 80:
                continue
            start = int(ch.get("start") or 0)
            if start in seen_starts:
                continue
            seen_starts.add(start)
            candidates.append((_region_signal(body), body))
    except Exception:  # noqa: BLE001 — 地图失败时回退锚词
        logger.debug("score chapter_map unavailable", exc_info=True)

    # 全部 ATX 评分标题（不只取最后一个）
    for m in _ATX_SCORE_RE.finditer(text):
        start = m.start()
        if start in seen_starts:
            continue
        title = (m.group("title") or "").strip()
        if is_cross_ref_title(title):
            continue
        seen_starts.add(start)
        body = _slice_from_start(text, start)
        if len(body) >= 80:
            candidates.append((_region_signal(body), body))

    if not candidates:
        start = pick_atx_start(text, _ATX_SCORE_RE)
        if start is None:
            start = pick_plain_anchor_start(text, _SCORE_ANCHORS)
        if start is not None:
            body = _slice_from_start(text, start)
            candidates.append((_region_signal(body), body))

    if not candidates:
        return []

    candidates.sort(key=lambda x: x[0], reverse=True)
    # 至多 3 段，去重正文前缀
    out: list[str] = []
    seen_prefix: set[str] = set()
    for _, body in candidates:
        prefix = body[:120]
        if prefix in seen_prefix:
            continue
        seen_prefix.add(prefix)
        out.append(body)
        if len(out) >= 3:
            break
    return out


def _region_signal(body: str) -> int:
    """内容信号：表密度、分值字样、因素列表。"""
    score = 0
    tables = len(re.findall(r"<table\b", body, flags=re.I))
    score += tables * 40
    for kw in ("分值", "评分因素", "评审因素", "最大值", "满分", "详细评审"):
        if kw in body:
            score += 8
    # 「xx分」出现次数
    score += min(30, len(re.findall(r"\d+(?:\.\d+)?\s*分", body)))
    score += min(20, body.count("\n") // 20)
    return score


def build_score_evidence_pack(markdown_text: str, *, max_chars: int = 28000) -> str:
    """拼接评分证据包（多区域），供 LLM / 正文补抽使用。"""
    regions = _score_candidate_regions(markdown_text)
    if not regions:
        text = markdown_text or ""
        if len(text) <= _CHUNK_LIMIT * 2:
            return text
        half = _CHUNK_LIMIT
        return f"{text[:half]}\n…（中间已省略）\n{text[-half:]}"
    if len(regions) == 1:
        return regions[0][:max_chars]
    # 多区均分截断
    budget = max_chars // len(regions)
    parts = [r[:budget] for r in regions]
    return "\n\n——\n\n".join(parts)


def _score_region_text(markdown_text: str) -> str:
    """截取评分相关正文：多区域证据包优先，兼容旧单窗行为。

    丢弃「见第六章《评标标准》」类交叉引用，避免抽成否决项噪声。
    """
    pack = build_score_evidence_pack(markdown_text)
    if pack.strip():
        return pack
    text = markdown_text or ""
    if not text.strip():
        return ""
    start = pick_atx_start(text, _ATX_SCORE_RE)
    if start is None:
        start = pick_plain_anchor_start(text, _SCORE_ANCHORS)
    if start is None:
        if len(text) <= _CHUNK_LIMIT * 2:
            return text
        half = _CHUNK_LIMIT
        return f"{text[:half]}\n…（中间已省略）\n{text[-half:]}"
    return _slice_from_start(text, start)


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


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _invoke_score_chunk(
    *,
    resolved: Any,
    rendered: RenderedPrompt,
) -> tuple[list[Any], list[Any], LlmResult, str]:
    """纯 HTTP + DTO 校验；不触碰调用方 Session / 不写 Usage。"""
    dto, llm_out, _, vstat = parse_llm_json(
        resolved=resolved,
        rendered=rendered,
        model=ScoreExtractLlmOutput,
        kind="评分",
        timeout_sec=90.0,
        db=None,
    )
    scores_raw = [item.model_dump(mode="json") for item in dto.scores]
    veto_raw = [item.model_dump(mode="json") for item in dto.veto]
    return scores_raw, veto_raw, llm_out, vstat


def _chat_extract_chunk(
    *,
    resolved: Any,
    excerpt: str,
    chunk_index: int,
    chunk_total: int,
    db: Session | None = None,  # noqa: ARG001 — 兼容旧调用；用量由主路径记录
    user_id: str | None = None,  # noqa: ARG001
    job_id: str | None = None,  # noqa: ARG001
    project_id: str | None = None,  # noqa: ARG001
) -> tuple[list[Any], list[Any], LlmResult, Any, str]:
    rendered = render_score_extract(
        score_excerpt=excerpt,
        chunk_index=chunk_index,
        chunk_total=chunk_total,
        max_tokens=score_max_tokens_for_excerpt(excerpt),
    )
    scores_raw, veto_raw, llm_out, vstat = _invoke_score_chunk(
        resolved=resolved, rendered=rendered
    )
    return scores_raw, veto_raw, llm_out, rendered, vstat


def _record_score_chunk_failure(
    db: Session,
    *,
    user_id: str,
    resolved: Any,
    chunk: str,
    chunk_index: int,
    chunk_total: int,
    job_id: str | None,
    project_id: str | None,
) -> None:
    try:
        fail_rendered = render_score_extract(
            score_excerpt=chunk,
            chunk_index=chunk_index,
            chunk_total=chunk_total,
            max_tokens=score_max_tokens_for_excerpt(chunk),
        )
        record_parse_usage(
            db,
            user_id=user_id,
            resolved=resolved,
            rendered=fail_rendered,
            llm_out=LlmResult(content="", usage=LlmUsage()),
            operation="extract_scores",
            status="failed",
            job_id=job_id,
            project_id=project_id,
            error_code="llm_error",
            validation_status="failed",
        )
    except Exception:  # noqa: BLE001
        pass


def _apply_score_chunk_success(
    db: Session,
    *,
    user_id: str,
    resolved: Any,
    scores_raw: list[Any],
    veto_raw: list[Any],
    llm_out: LlmResult,
    rendered: RenderedPrompt,
    vstat: str,
    job_id: str | None,
    project_id: str | None,
    all_scores_raw: list[Any],
    all_veto_raw: list[Any],
) -> tuple[int, int, int]:
    """主线程合并段结果并记账；返回本段 token 增量。"""
    all_scores_raw.extend(scores_raw)
    all_veto_raw.extend(veto_raw)
    record_parse_usage(
        db,
        user_id=user_id,
        resolved=resolved,
        rendered=rendered,
        llm_out=llm_out,
        operation="extract_scores",
        status="succeeded",
        job_id=job_id,
        project_id=project_id,
        validation_status=vstat,
    )
    return (
        llm_out.usage.prompt_tokens,
        llm_out.usage.completion_tokens,
        llm_out.usage.total_tokens,
    )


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
    chunk_parallelism: int | None = None,
) -> dict[str, Any]:
    """评分抽取：HTML 表规则优先；无表时 quality 档走 LLM。

    - 已有可用 scores 时跳过
    - light 档仍可走表规则（零成本）；无表则 skipped_light
    - LLM 全窗失败写 score_extract=failed（供 partial 门禁）
    - chunk_parallelism：显式覆盖分窗并行度（嵌套在 overview||scores 时传 1）
    """
    existing = normalize_score_items(structure.get("scores") or [])
    if existing:
        return structure
    if not (markdown_text or "").strip():
        return structure

    # 规则优先：MinerU HTML 评分表拆行 + 四分类（不消耗 token）
    table = parse_score_tables(markdown_text)
    region_for_prose = build_score_evidence_pack(markdown_text)
    prose_rows = normalize_score_items(
        extract_prose_score_items(region_for_prose), default_source="prose"
    )

    # 分值构成正文齐全 → 与表内评审标准合并（优先于残表误 accepted）
    if prose_items_look_complete(prose_rows):
        merged = merge_prose_with_table_details(
            prose_rows,
            list(table.get("rows") or []),
        )
        merged = polish_score_rows_from_markdown(markdown_text, merged)
        scores = normalize_score_items(merged, default_source="prose")
        veto = extract_veto_rules(markdown_text)
        structure = dict(structure)
        structure["scores"] = scores
        structure["veto"] = veto
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "prose+table" if table.get("row_count") else "prose"
        quality["score_count"] = len(scores)
        quality["score_table_count"] = table.get("table_count") or 0
        quality["score_sum_check"] = table.get("sum_check")
        quality["veto_extract"] = "rule" if veto else "rule_empty"
        quality["veto_count"] = len(veto)
        quality["score_region_chars"] = len(region_for_prose)
        structure["quality"] = quality
        return structure

    if table.get("accepted") and table["row_count"] >= 3:
        scores = normalize_score_items(table["rows"], default_source="table")
        # 否决通道独立：表规则成功后仍抽 veto，不短路
        veto = extract_veto_rules(markdown_text)
        structure = dict(structure)
        structure["scores"] = scores
        structure["veto"] = veto
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "table"
        quality["score_count"] = len(scores)
        quality["score_sum_check"] = table["sum_check"]
        quality["score_table_count"] = table["table_count"]
        quality["veto_extract"] = "rule" if veto else "rule_empty"
        quality["veto_count"] = len(veto)
        structure["quality"] = quality
        return structure

    # （旧 prose-only 短路已上移并改为与表细则合并）

    # partial：表行或正文补抽已有可用项；落盘前一律 normalize（保证稳定 id）
    partial_rows = list(table.get("rows") or []) if table.get("accepted_partial") else []
    if not partial_rows and prose_rows:
        partial_rows = prose_rows
    elif partial_rows and prose_rows:
        partial_rows = merge_score_item_lists(
            normalize_score_items(partial_rows, default_source="table"),
            prose_rows,
        )
    elif partial_rows:
        partial_rows = normalize_score_items(partial_rows, default_source="table")

    if partial_rows and quality_tier == "light":
        veto = extract_veto_rules(markdown_text)
        structure = dict(structure)
        structure["scores"] = partial_rows
        structure["veto"] = veto
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "table_partial"
        quality["score_count"] = len(partial_rows)
        quality["score_sum_check"] = table.get("sum_check")
        quality["score_table_count"] = table.get("table_count") or 0
        quality["veto_extract"] = "rule" if veto else "rule_empty"
        quality["veto_count"] = len(veto)
        structure["quality"] = quality
        return structure

    if quality_tier == "light":
        quality = dict(structure.get("quality") or {})
        quality["score_extract"] = "skipped_light"
        structure = dict(structure)
        structure["quality"] = quality
        return structure

    if not user_id:
        # 无用户上下文时：有 partial 则落盘，避免静默为空
        if partial_rows:
            veto = extract_veto_rules(markdown_text)
            structure = dict(structure)
            structure["scores"] = partial_rows
            structure["veto"] = veto
            quality = dict(structure.get("quality") or {})
            quality["score_extract"] = "table_partial"
            quality["score_count"] = len(partial_rows)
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
        logger.info("跳过 LLM 评分抽取：未配置可用模型 user=%s", user_id)
        quality = dict(structure.get("quality") or {})
        if partial_rows:
            structure = dict(structure)
            structure["scores"] = partial_rows
            structure["veto"] = extract_veto_rules(markdown_text)
            quality["score_extract"] = "table_partial"
            quality["score_count"] = len(partial_rows)
        else:
            quality["score_extract"] = "skipped_no_model"
        structure = dict(structure)
        structure["quality"] = quality
        return structure

    region = region_for_prose or _score_region_text(markdown_text)
    chunks = _iter_score_chunks(region)
    if not chunks:
        quality = dict(structure.get("quality") or {})
        if partial_rows:
            structure = dict(structure)
            structure["scores"] = partial_rows
            structure["veto"] = extract_veto_rules(markdown_text)
            quality["score_extract"] = "table_partial"
            quality["score_count"] = len(partial_rows)
            quality["score_region_chars"] = len(region)
            structure["quality"] = quality
            return structure
        quality["score_extract"] = "failed"
        quality["score_region_chars"] = len(region)
        structure = dict(structure)
        structure["quality"] = quality
        return structure

    all_scores_raw: list[Any] = []
    all_veto_raw: list[Any] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    succeeded_chunks = 0
    last_rendered = None
    last_llm: LlmResult | None = None
    chunk_total = len(chunks)
    if chunk_parallelism is None:
        parallelism = _llm_job_parallelism()
    else:
        parallelism = max(1, min(3, int(chunk_parallelism or 1)))
    use_parallel = parallelism > 1 and chunk_total > 1

    try:
        if use_parallel:
            # 主线程装配 prompt；线程池仅并行 HTTP；按窗序合并/Usage 回主线程
            prepared: list[tuple[int, str, RenderedPrompt]] = []
            for idx, chunk in enumerate(chunks, start=1):
                rendered = render_score_extract(
                    score_excerpt=chunk,
                    chunk_index=idx,
                    chunk_total=chunk_total,
                    max_tokens=score_max_tokens_for_excerpt(chunk),
                )
                prepared.append((idx, chunk, rendered))
            logger.info(
                "score_extract parallel chunks=%s workers=%s",
                chunk_total,
                parallelism,
            )
            collected: dict[
                int, tuple[list[Any], list[Any], LlmResult, RenderedPrompt, str] | None
            ] = {}
            pool = ThreadPoolExecutor(max_workers=parallelism)
            try:
                futures = {
                    pool.submit(
                        _invoke_score_chunk,
                        resolved=resolved,
                        rendered=rendered,
                    ): (idx, chunk, rendered)
                    for idx, chunk, rendered in prepared
                }
                for fut in as_completed(futures):
                    idx, chunk, rendered = futures[fut]
                    try:
                        scores_raw, veto_raw, llm_out, vstat = fut.result()
                    except LlmError as exc:
                        logger.warning(
                            "评分段 %s/%s 失败：%s", idx, chunk_total, exc.message
                        )
                        _record_score_chunk_failure(
                            db,
                            user_id=user_id,
                            resolved=resolved,
                            chunk=chunk,
                            chunk_index=idx,
                            chunk_total=chunk_total,
                            job_id=job_id,
                            project_id=project_id,
                        )
                        collected[idx] = None
                        continue
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "评分段 %s/%s 并行异常：%s", idx, chunk_total, exc
                        )
                        _record_score_chunk_failure(
                            db,
                            user_id=user_id,
                            resolved=resolved,
                            chunk=chunk,
                            chunk_index=idx,
                            chunk_total=chunk_total,
                            job_id=job_id,
                            project_id=project_id,
                        )
                        collected[idx] = None
                        continue
                    collected[idx] = (scores_raw, veto_raw, llm_out, rendered, vstat)
            finally:
                # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
                pool.shutdown(wait=True, cancel_futures=True)
            for idx in range(1, chunk_total + 1):
                item = collected.get(idx)
                if item is None:
                    continue
                scores_raw, veto_raw, llm_out, rendered, vstat = item
                last_rendered = rendered
                last_llm = llm_out
                pt, ct, tt = _apply_score_chunk_success(
                    db,
                    user_id=user_id,
                    resolved=resolved,
                    scores_raw=scores_raw,
                    veto_raw=veto_raw,
                    llm_out=llm_out,
                    rendered=rendered,
                    vstat=vstat,
                    job_id=job_id,
                    project_id=project_id,
                    all_scores_raw=all_scores_raw,
                    all_veto_raw=all_veto_raw,
                )
                prompt_tokens += pt
                completion_tokens += ct
                total_tokens += tt
                succeeded_chunks += 1
        else:
            for idx, chunk in enumerate(chunks, start=1):
                try:
                    scores_raw, veto_raw, llm_out, rendered, vstat = _chat_extract_chunk(
                        resolved=resolved,
                        excerpt=chunk,
                        chunk_index=idx,
                        chunk_total=chunk_total,
                    )
                except LlmError as exc:
                    logger.warning(
                        "评分段 %s/%s 失败：%s", idx, chunk_total, exc.message
                    )
                    _record_score_chunk_failure(
                        db,
                        user_id=user_id,
                        resolved=resolved,
                        chunk=chunk,
                        chunk_index=idx,
                        chunk_total=chunk_total,
                        job_id=job_id,
                        project_id=project_id,
                    )
                    continue
                last_rendered = rendered
                last_llm = llm_out
                pt, ct, tt = _apply_score_chunk_success(
                    db,
                    user_id=user_id,
                    resolved=resolved,
                    scores_raw=scores_raw,
                    veto_raw=veto_raw,
                    llm_out=llm_out,
                    rendered=rendered,
                    vstat=vstat,
                    job_id=job_id,
                    project_id=project_id,
                    all_scores_raw=all_scores_raw,
                    all_veto_raw=all_veto_raw,
                )
                prompt_tokens += pt
                completion_tokens += ct
                total_tokens += tt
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
        quality = dict(structure.get("quality") or {})
        structure = dict(structure)
        if partial_rows:
            structure["scores"] = partial_rows
            structure["veto"] = extract_veto_rules(markdown_text)
            quality["score_extract"] = "table_partial"
            quality["score_count"] = len(partial_rows)
        else:
            quality["score_extract"] = "failed"
        quality["score_region_chars"] = len(region)
        structure["quality"] = quality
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
        quality = dict(structure.get("quality") or {})
        structure = dict(structure)
        if partial_rows:
            structure["scores"] = partial_rows
            structure["veto"] = extract_veto_rules(markdown_text)
            quality["score_extract"] = "table_partial"
            quality["score_count"] = len(partial_rows)
        else:
            quality["score_extract"] = "failed"
        quality["score_region_chars"] = len(region)
        quality["score_chunks"] = len(chunks)
        quality["score_chunks_ok"] = 0
        structure["quality"] = quality
        return structure

    assert last_rendered is not None and last_llm is not None

    scores = merge_score_item_lists(
        normalize_score_items(all_scores_raw, default_source="llm")
    )
    # 表/正文 partial 与 LLM 合并：细则更长者优先，不丢已有表行
    if partial_rows:
        scores = merge_score_item_lists(partial_rows, scores)
    veto = merge_score_item_lists(
        normalize_score_items(all_veto_raw, default_source="llm")
    )
    # 与规则否决合并，避免 LLM 空结果丢掉原文废标句
    veto = merge_veto_lists(extract_veto_rules(markdown_text), veto)
    scores = _scrub_truncation_noise(scores)
    veto = _scrub_truncation_noise(veto)
    for item in scores:
        if item.get("confidence") is None:
            item["confidence"] = 0.7
        if not item.get("category"):
            item["category"] = classify_score_row(
                str(item.get("name") or ""),
                str(item.get("detail") or ""),
                str(item.get("section") or ""),
            )
    for item in veto:
        if item.get("confidence") is None:
            item["confidence"] = 0.7

    structure = dict(structure)
    structure["scores"] = scores
    structure["veto"] = veto
    quality = dict(structure.get("quality") or {})
    if scores and partial_rows and succeeded_chunks > 0:
        quality["score_extract"] = "llm+table_partial"
    elif scores:
        quality["score_extract"] = "llm"
    else:
        quality["score_extract"] = "llm_empty"
    quality["score_count"] = len(scores)
    quality["veto_count"] = len(veto)
    quality["veto_extract"] = "llm+rule" if veto else "llm_empty"
    quality["score_chunks"] = len(chunks)
    quality["score_chunks_ok"] = succeeded_chunks
    quality["score_region_chars"] = len(region)
    if table.get("sum_check"):
        quality["score_sum_check"] = table["sum_check"]
    structure["quality"] = quality
    return structure
