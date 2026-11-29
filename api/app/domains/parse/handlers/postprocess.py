"""解析 Job：结构后处理、阶段检查点与结果发布。"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.domains.jobs.fencing import ExecutionClaim
from app.domains.jobs.models import Job
from app.domains.parse.models import ParseResult
from app.domains.parse.completeness import apply_parse_completeness
from app.domains.parse.preview import publish_parse_preview
from app.domains.parse.service import upsert_parse_result
from app.domains.parse.tech_dir_extract import enrich_structure_with_llm_tech_dir
from app.domains.parse.score_items import normalize_score_items

logger = logging.getLogger(__name__)


def _annotate_absent_modules(structure: dict) -> dict:
    """清单/暗标：无内容时记 absent，避免与抽取失败混淆。"""
    quality = dict(structure.get("quality") or {})
    items = structure.get("boq_items") if isinstance(structure.get("boq_items"), list) else []
    boq = structure.get("boq") if isinstance(structure.get("boq"), str) else ""
    if items or (boq and len(boq.strip()) > 40):
        quality["boq_status"] = "done"
    else:
        quality["boq_status"] = "absent"
        quality["boq_note"] = "源文件未包含清单明细"
    overview = structure.get("overview") if isinstance(structure.get("overview"), dict) else {}
    dark = str(overview.get("dark_create") or overview.get("dark_requirements") or "").strip()
    if dark:
        quality["dark_status"] = "done"
    else:
        quality["dark_status"] = "absent"
        quality["dark_note"] = "原文未明确暗标要求"
    structure = dict(structure)
    structure["quality"] = quality
    return structure


def _checkpoint(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    project_id: str,
    structure: dict,
    *,
    markdown_path: str | None,
    stage: str,
    running: str | None = None,
) -> None:
    """阶段完成：仅发 Job preview（不中途 upsert，避免冲掉用户已保存评分/概况）。"""
    _ = project_id, markdown_path
    structure = _annotate_absent_modules(structure)
    publish_parse_preview(db, job, structure, claim=claim, stage=stage, running=running)



def _fill_tech_dir_from_scores(structure: dict) -> dict:
    """无目录模板时，用「技术类」评分项名称作为技术标目录依据。"""
    overview = dict(structure.get("overview") or {})
    existing = overview.get("tech_dir")
    if isinstance(existing, list) and any(str(x).strip() for x in existing):
        return structure
    scores = structure.get("scores") if isinstance(structure.get("scores"), list) else []
    names: list[str] = []
    seen: set[str] = set()
    categorized = False
    for item in scores:
        if not isinstance(item, dict):
            continue
        cat = str(item.get("category") or "").strip().lower()
        if cat:
            categorized = True
            if cat != "tech":
                continue
        name = str(item.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
        if len(names) >= 40:
            break
    # 已有 category 却无 tech 项 → 不回退灌入报价/商务
    if categorized and not names:
        return structure
    if not names:
        return structure
    overview["tech_dir"] = names
    overview["tech_dir_source"] = "score_items"
    quality = dict(structure.get("quality") or {})
    quality["tech_dir_extract"] = "from_scores"
    quality["tech_dir_count"] = len(names)
    structure = dict(structure)
    structure["overview"] = overview
    structure["quality"] = quality
    return structure


def _maybe_tech_dir_llm_fallback(
    db: Session,
    *,
    job: Job,
    text: str,
    structure: dict,
    quality_tier: str,
    model_ref: str | None,
) -> dict:
    """启发式与评分派生皆空时，quality 档才 LLM 兑底（非盲抽）。"""
    structure = _fill_tech_dir_from_scores(structure)
    overview = structure.get("overview") if isinstance(structure.get("overview"), dict) else {}
    existing = overview.get("tech_dir") if isinstance(overview, dict) else None
    if isinstance(existing, list) and any(str(x).strip() for x in existing):
        return structure
    if quality_tier == "light":
        return structure
    return enrich_structure_with_llm_tech_dir(
        db,
        user_id=job.user_id,
        markdown_text=text,
        structure=structure,
        job_id=job.id,
        project_id=job.project_id,
        quality_tier=quality_tier,
        model_ref=model_ref,
    )

def _preserve_prior_scores_on_failure(
    db: Session,
    project_id: str,
    structure: dict,
) -> dict:
    """P5：本次评分失败/空结果时，不覆盖库内已成功评分。"""
    scores = structure.get("scores") if isinstance(structure.get("scores"), list) else []
    if scores:
        return structure
    quality = dict(structure.get("quality") or {})
    extract = quality.get("score_extract")
    if extract in (
        "skipped_light",
        "preserved",
        "table",
        "table_partial",
        "llm",
        "llm+table_partial",
    ):
        return structure
    row = db.get(ParseResult, project_id) if project_id else None
    if row is None:
        return structure
    try:
        old_scores = json.loads(row.scores_json or "[]")
        old_veto = json.loads(row.veto_json or "[]")
    except json.JSONDecodeError:
        return structure
    if not isinstance(old_scores, list) or not old_scores:
        return structure
    structure = dict(structure)
    structure["scores"] = normalize_score_items(old_scores)
    if isinstance(old_veto, list) and old_veto:
        structure["veto"] = normalize_score_items(old_veto)
    quality["score_extract"] = "preserved_on_fail"
    quality["scores_preserved_on_fail"] = True
    structure["quality"] = quality
    return structure


def _publish_parse_result(
    db: Session,
    project_id: str,
    structure: dict,
    *,
    markdown_path: str | None,
    job: Job | None = None,
    claim: ExecutionClaim | None = None,
) -> str:
    """评分兜底目录 → 完成度 → 与 CAS 同事务落库；返回 parse_status。

    正式路径禁止再走会 commit 的 progress preview，以免切断 CAS 事务。
    """
    from app.domains.jobs.fencing import write_publication_receipt

    structure = _annotate_absent_modules(structure)
    structure = _preserve_prior_scores_on_failure(db, project_id, structure)
    structure = _fill_tech_dir_from_scores(structure)
    parse_status = apply_parse_completeness(structure)
    upsert_parse_result(
        db,
        project_id,
        overview=structure["overview"],
        scores=structure["scores"],
        veto=structure["veto"],
        quality=structure["quality"],
        boq=structure.get("boq"),
        boq_items=structure.get("boq_items"),
        markdown_path=markdown_path,
        parse_status=parse_status,
        commit=False,
    )
    if job is not None and claim is not None:
        write_publication_receipt(
            job,
            claim,
            phase="parse_committed",
            extra={
                "project_id": project_id,
                "parse_status": parse_status,
                "section_count": (structure.get("quality") or {}).get("section_count", 0),
            },
        )
    db.commit()
    return parse_status


def _preserve_user_overview_fields(structure: dict, existing: ParseResult | None) -> dict:
    """重抽时保留用户已选标段、目录依据手改，以及已确认的概况/评分。"""
    if existing is None:
        return structure
    try:
        old = json.loads(existing.overview_json or "{}")
    except json.JSONDecodeError:
        return structure
    if not isinstance(old, dict):
        return structure
    overview = dict(structure.get("overview") or {})
    if old.get("selected_lot_id"):
        overview["selected_lot_id"] = old["selected_lot_id"]
    for key in (
        "existing_toc",
        "existing_toc_text",
        "basis_mode",
        "part_basis_text",
        "doc_toc",
    ):
        if key in old and old[key] is not None:
            overview[key] = old[key]
    # 用户已编辑确认的概况不被重抽覆盖
    if old.get("summary_user_edited") and isinstance(old.get("summary"), str) and old["summary"].strip():
        overview["summary"] = old["summary"]
        overview["summary_user_edited"] = True
        if old.get("summary_source"):
            overview["summary_source"] = old["summary_source"]
        if isinstance(old.get("facts"), dict):
            overview["facts"] = old["facts"]
        if isinstance(old.get("missing_fields"), list):
            overview["missing_fields"] = old["missing_fields"]
    structure = dict(structure)
    structure["overview"] = overview

    try:
        old_q = json.loads(existing.quality_json or "{}")
    except json.JSONDecodeError:
        old_q = {}
    if isinstance(old_q, dict) and old_q.get("scores_user_edited"):
        try:
            scores = json.loads(existing.scores_json or "[]")
            veto = json.loads(existing.veto_json or "[]")
        except json.JSONDecodeError:
            scores, veto = [], []
        structure["scores"] = normalize_score_items(scores)
        structure["veto"] = normalize_score_items(veto)
        quality = dict(structure.get("quality") or {})
        quality["scores_user_edited"] = True
        quality["score_extract"] = "preserved"
        structure["quality"] = quality
    return structure
