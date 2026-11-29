"""解析 Job：启发式抽取后的 LLM 增强编排。"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session

from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.parse.models import ParseResult
from app.domains.parse.preview import publish_parse_preview
from app.domains.parse.score_extract import enrich_structure_with_llm_scores
from app.domains.parse.overview_extract import enrich_structure_with_llm_overview
from app.domains.parse.score_items import normalize_score_items
from app.domains.parse.handlers.postprocess import (
    _annotate_absent_modules,
    _checkpoint,
    _maybe_tech_dir_llm_fallback,
    _preserve_user_overview_fields,
)
from app.domains.parse.handlers.sidecar import (
    _bind_allows_concurrent_sessions,
    _llm_job_parallelism,
    _merge_overview_scores_structures,
    _run_enrich_sidecar,
)

logger = logging.getLogger(__name__)


def _enrich_after_heuristic(
    db: Session,
    *,
    job: Job,
    claim: ExecutionClaim,
    text: str,
    structure: dict,
    quality_tier: str,
    model_ref: str | None,
    preserve_scores: bool = False,
    refresh_scores: bool = False,
    markdown_path: str | None = None,
) -> dict:
    """启发式之后：可选概况 LLM、评分 LLM；可保留已有评分。

    refresh_scores：保留库内概况，只重跑评分多段抽取（避免多耗一次概况 LLM）。
    各阶段发布 parse_preview，供前端模块渐进展示。
    双 LLM 正常路径（非 preserve / 非 refresh-only / 非 light）且并行度>1 时，
    概况与评分用独立短会话并发，合并后一次 checkpoint。
    StaticPool 单连接下禁止双写 sidecar，回退串行（与「落库主线程」一致）。
    """
    project_id = job.project_id or ""
    existing = (
        db.get(ParseResult, job.project_id)
        if (preserve_scores or refresh_scores)
        else None
    )

    structure = _annotate_absent_modules(structure)
    _checkpoint(
        db,
        job,
        claim,
        project_id,
        structure,
        markdown_path=markdown_path,
        stage="heuristic",
    )

    run_overview_llm = not (refresh_scores and existing is not None)
    run_scores_full = not (preserve_scores and existing is not None)
    parallelism = _llm_job_parallelism()
    # 主线程捕获引擎；StaticPool 单连接下禁止双写 sidecar，回退串行
    bind = db.get_bind()
    # 仅清晰双 LLM 路径并行；概况内 facts→summary 仍串行
    can_parallel = (
        parallelism > 1
        and run_overview_llm
        and run_scores_full
        and quality_tier != "light"
        and _bind_allows_concurrent_sessions(bind)
    )

    if can_parallel:
        publish_parse_preview(
            db, job, structure, claim=claim, stage="enrich", running="overview+scores"
        )
        logger.info(
            "parse enrich parallel overview||scores project=%s workers=2",
            project_id,
        )
        enrich_kwargs = dict(
            user_id=job.user_id,
            markdown_text=text,
            job_id=job.id,
            project_id=job.project_id,
            quality_tier=quality_tier,
            model_ref=model_ref,
        )
        # 池内只拿 bind 开 sidecar（勿触碰主 Session）
        pool = ThreadPoolExecutor(max_workers=2)
        try:
            fut_ov = pool.submit(
                _run_enrich_sidecar,
                bind,
                enrich_structure_with_llm_overview,
                structure=structure,
                **enrich_kwargs,
            )
            fut_sc = pool.submit(
                _run_enrich_sidecar,
                bind,
                enrich_structure_with_llm_scores,
                structure=structure,
                score_chunk_parallelism=1,
                **enrich_kwargs,
            )
            ov_struct = fut_ov.result()
            sc_struct = fut_sc.result()
        finally:
            # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
            pool.shutdown(wait=True, cancel_futures=True)
        structure = _merge_overview_scores_structures(ov_struct, sc_struct)
        structure = _maybe_tech_dir_llm_fallback(
            db,
            job=job,
            text=text,
            structure=structure,
            quality_tier=quality_tier,
            model_ref=model_ref,
        )
        out = _preserve_user_overview_fields(structure, existing)
        _checkpoint(
            db,
            job,
            claim,
            project_id,
            out,
            markdown_path=markdown_path,
            stage="scores",
        )
        return out

    if refresh_scores and existing is not None:
        try:
            old_ov = json.loads(existing.overview_json or "{}")
        except json.JSONDecodeError:
            old_ov = {}
        if isinstance(old_ov, dict) and isinstance(old_ov.get("summary"), str) and old_ov["summary"].strip():
            overview = dict(structure.get("overview") or {})
            overview["summary"] = old_ov["summary"]
            if old_ov.get("summary_source"):
                overview["summary_source"] = old_ov["summary_source"]
            if isinstance(old_ov.get("facts"), dict):
                overview["facts"] = old_ov["facts"]
            if isinstance(old_ov.get("missing_fields"), list):
                overview["missing_fields"] = old_ov["missing_fields"]
            if old_ov.get("summary_user_edited"):
                overview["summary_user_edited"] = True
            structure["overview"] = overview
            quality = dict(structure.get("quality") or {})
            quality["overview_extract"] = "preserved_on_score_refresh"
            structure["quality"] = quality
    else:
        publish_parse_preview(db, job, structure, claim=claim, stage="overview", running="overview")
        structure = enrich_structure_with_llm_overview(
            db,
            user_id=job.user_id,
            markdown_text=text,
            structure=structure,
            job_id=job.id,
            project_id=job.project_id,
            quality_tier=quality_tier,
            model_ref=model_ref,
        )
        _checkpoint(
            db,
            job,
            claim,
            project_id,
            structure,
            markdown_path=markdown_path,
            stage="overview",
        )
        # 技术标目录：评分派生优先；皆空时再 LLM 兑底（见 _maybe_tech_dir_llm_fallback）

    if preserve_scores and existing is not None:
        try:
            scores = json.loads(existing.scores_json or "[]")
        except json.JSONDecodeError:
            scores = []
        try:
            veto = json.loads(existing.veto_json or "[]")
        except json.JSONDecodeError:
            veto = []
        structure["scores"] = normalize_score_items(scores)
        structure["veto"] = normalize_score_items(veto)
        # 库内无评分时仍尝试 HTML 表规则（零成本，不抹掉后续 preserve 语义）
        if not structure["scores"]:
            structure = enrich_structure_with_llm_scores(
                db,
                user_id=job.user_id,
                markdown_text=text,
                structure=structure,
                job_id=job.id,
                project_id=job.project_id,
                quality_tier=quality_tier,
                model_ref=model_ref,
            )
        quality = dict(structure.get("quality") or {})
        if quality.get("score_extract") not in (
            "table",
            "table_partial",
            "llm",
            "llm+table_partial",
            "llm_empty",
            "failed",
        ):
            quality["score_extract"] = "preserved"
        quality["re_extract"] = True
        quality["quality_tier"] = quality_tier
        # light 回填只改标题/目录/清单，不抹掉已 LLM 整理的概况
        if quality_tier == "light":
            try:
                old_ov = json.loads(existing.overview_json or "{}")
            except json.JSONDecodeError:
                old_ov = {}
            if (
                isinstance(old_ov, dict)
                and (
                    old_ov.get("summary_user_edited")
                    or (
                        old_ov.get("summary_source") == "llm"
                        and isinstance(old_ov.get("summary"), str)
                        and len(old_ov["summary"].strip()) >= 80
                    )
                )
            ):
                overview = dict(structure.get("overview") or {})
                overview["summary"] = old_ov["summary"]
                overview["summary_source"] = old_ov.get("summary_source") or "llm"
                if old_ov.get("summary_user_edited"):
                    overview["summary_user_edited"] = True
                if isinstance(old_ov.get("facts"), dict):
                    overview["facts"] = old_ov["facts"]
                if isinstance(old_ov.get("missing_fields"), list):
                    overview["missing_fields"] = old_ov["missing_fields"]
                structure["overview"] = overview
                quality["overview_extract"] = "preserved_llm"
            # light：保留已 LLM 抽到的技术标目录要求
            old_tech = old_ov.get("tech_dir") if isinstance(old_ov, dict) else None
            new_tech = (structure.get("overview") or {}).get("tech_dir") if isinstance(structure.get("overview"), dict) else None
            if (
                isinstance(old_ov, dict)
                and old_ov.get("tech_dir_source") in ("llm", "score_items")
                and isinstance(old_tech, list)
                and len(old_tech) > 0
                and not (isinstance(new_tech, list) and len(new_tech) > 0)
            ):
                overview = dict(structure.get("overview") or {})
                overview["tech_dir"] = old_tech
                overview["tech_dir_source"] = old_ov.get("tech_dir_source") or "llm"
                structure["overview"] = overview
                quality["tech_dir_extract"] = "preserved_llm"
        structure["quality"] = quality
        out = _preserve_user_overview_fields(structure, existing)
        _checkpoint(
            db,
            job,
            claim,
            project_id,
            out,
            markdown_path=markdown_path,
            stage="scores",
        )
        return out

    publish_parse_preview(db, job, structure, claim=claim, stage="scores", running="scores")
    structure = enrich_structure_with_llm_scores(
        db,
        user_id=job.user_id,
        markdown_text=text,
        structure=structure,
        job_id=job.id,
        project_id=job.project_id,
        quality_tier=quality_tier,
        model_ref=model_ref,
    )
    if preserve_scores:
        quality = dict(structure.get("quality") or {})
        quality["re_extract"] = True
        structure["quality"] = quality
    if refresh_scores:
        quality = dict(structure.get("quality") or {})
        quality["re_extract"] = True
        quality["scores_refreshed"] = True
        structure["quality"] = quality
    structure = _maybe_tech_dir_llm_fallback(
        db,
        job=job,
        text=text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
    )
    out = _preserve_user_overview_fields(structure, existing)
    _checkpoint(
        db,
        job,
        claim,
        project_id,
        out,
        markdown_path=markdown_path,
        stage="scores",
    )
    return out
