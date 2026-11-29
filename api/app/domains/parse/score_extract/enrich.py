"""评分抽取：表规则优先 + 多块 LLM 补全的结构增强入口。"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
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
from app.integrations.llm.base import LlmError, LlmResult
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.prompts.base import RenderedPrompt
from app.integrations.llm.prompts.parse import render_score_extract, score_max_tokens_for_excerpt
from app.domains.parse.score_extract.llm_chunks import (
    _apply_score_chunk_success,
    _chat_extract_chunk,
    _invoke_score_chunk,
    _llm_job_parallelism,
    _record_score_chunk_failure,
)
from app.domains.parse.score_extract.region import (
    _iter_score_chunks,
    _score_region_text,
    _scrub_truncation_noise,
    build_score_evidence_pack,
    merge_score_item_lists,
)

logger = logging.getLogger(__name__)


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
