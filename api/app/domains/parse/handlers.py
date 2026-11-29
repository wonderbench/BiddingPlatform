"""解析 Job 处理器（供 Worker 同步调用）。"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.core.files import atomic_publish_text
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.jobs.models import Job
from app.domains.parse.enums import ParseStatus
from app.domains.parse.models import ParseResult
from app.domains.parse.completeness import apply_parse_completeness
from app.domains.parse.preview import publish_parse_preview
from app.domains.parse.service import upsert_parse_result
from app.domains.parse.structure import extract_structure_from_markdown
from app.domains.parse.score_extract import enrich_structure_with_llm_scores
from app.domains.parse.overview_extract import enrich_structure_with_llm_overview
from app.domains.parse.tech_dir_extract import enrich_structure_with_llm_tech_dir
from app.domains.parse.score_items import normalize_score_items
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.sources.models import SourceFile
from app.integrations.mineru import MineruError, parse_document_to_markdown

logger = logging.getLogger(__name__)


def _llm_job_parallelism() -> int:
    return max(1, min(3, int(get_settings().LLM_JOB_PARALLELISM or 1)))


def _bind_allows_concurrent_sessions(bind: Any) -> bool:
    """StaticPool 单连接下禁止双写 sidecar，回退串行（与「落库主线程」一致）。"""
    pool = getattr(bind, "pool", None)
    return not isinstance(pool, StaticPool)


def _sidecar_session(bind: Any) -> Session:
    """短会话：引擎须在主线程捕获后传入，勿在池线程触碰主 Session。"""
    return sessionmaker(bind=bind, autoflush=False, autocommit=False)()


def _run_enrich_sidecar(
    bind: Any,
    enrich_fn: Callable[..., dict[str, Any]],
    *,
    structure: dict,
    user_id: str | None,
    markdown_text: str,
    job_id: str | None,
    project_id: str | None,
    quality_tier: str,
    model_ref: str | None,
    score_chunk_parallelism: int | None = None,
) -> dict[str, Any]:
    """独立短会话跑单路 enrich（可写 Usage）；提交后关闭。"""
    side = _sidecar_session(bind)
    try:
        kwargs: dict[str, Any] = dict(
            user_id=user_id,
            markdown_text=markdown_text,
            structure=dict(structure),
            job_id=job_id,
            project_id=project_id,
            quality_tier=quality_tier,
            model_ref=model_ref,
        )
        # 嵌套在 overview||scores 时关闭分窗并行，避免突破 Job 内并发上限
        if score_chunk_parallelism is not None:
            kwargs["chunk_parallelism"] = score_chunk_parallelism
        result = enrich_fn(side, **kwargs)
        side.commit()
        return result
    except Exception:
        side.rollback()
        raise
    finally:
        side.close()


def _merge_overview_scores_structures(
    ov_struct: dict[str, Any], sc_struct: dict[str, Any]
) -> dict[str, Any]:
    """概况结果为底，叠加评分/否决及其 quality 字段。"""
    out = dict(ov_struct)
    out["scores"] = sc_struct.get("scores", out.get("scores"))
    out["veto"] = sc_struct.get("veto", out.get("veto"))
    q = dict(out.get("quality") or {})
    for key, value in (sc_struct.get("quality") or {}).items():
        if key.startswith("score_") or key.startswith("veto_"):
            q[key] = value
    out["quality"] = q
    return out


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


class ParseJobError(Exception):
    """可转为 Job FAILED 的业务错误。retryable=False 表示配置缺失等确定性错误，勿原样重试。"""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.message = message
        self.retryable = retryable
        super().__init__(message)


def _assert_publish(db: Session, job: Job, claim: ExecutionClaim) -> None:
    try:
        require_publish(db, job, claim)
    except LeaseLostError as exc:
        db.rollback()
        raise ParseJobError(exc.message) from exc


def handle_parse_markdown(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="parse_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")

    payload = json.loads(job.payload_json or "{}")
    source_file_id = payload.get("source_file_id")
    quality_tier = payload.get("quality_tier") or "quality"
    model_ref = payload.get("model_ref")
    if not source_file_id:
        raise ParseJobError("Job payload 缺少 source_file_id")

    source = db.get(SourceFile, source_file_id)
    if source is None or source.project_id != project_id:
        raise ParseJobError("源文件不存在或不属于该项目")

    files_root = Path(get_settings().FILES_ROOT)
    abs_path = files_root / source.path
    if not abs_path.is_file():
        raise ParseJobError(f"源文件缺失: {source.path}")

    text = abs_path.read_text(encoding="utf-8", errors="replace")
    from app.domains.parse.source_set import merge_addendum_markdown

    merged = merge_addendum_markdown(db, project_id, files_root, text, skip_source_id=source.id)
    markdown_path = source.path
    if merged != text:
        # 补遗参与了解析：另存合并稿（带「# 补遗」来源标记）供原文预览、重抽与规划共用；上传原件不动
        markdown_path = f"projects/{project_id}/parse_md_{uuid4().hex[:8]}.md"
        atomic_publish_text(files_root, markdown_path, merged)
    text = merged
    structure = extract_structure_from_markdown(text, source.original_name)
    structure = _enrich_after_heuristic(
        db,
        job=job,
        claim=claim,
        text=text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
        markdown_path=markdown_path,
    )
    resolve_meta = payload.get("model_resolve")
    if isinstance(resolve_meta, dict) and resolve_meta:
        quality = dict(structure.get("quality") or {})
        quality.update({k: v for k, v in resolve_meta.items() if v})
        structure["quality"] = quality

    # 无补遗时直接复用已上传文件作为 markdown_path
    _assert_publish(db, job, claim)
    parse_status = _publish_parse_result(
        db, project_id, structure, markdown_path=markdown_path, job=job, claim=claim
    )
    return {
        "project_id": project_id,
        "markdown_path": markdown_path,
        "section_count": structure["quality"].get("section_count", 0),
        "parse_status": parse_status,
        "formal_published": True,
        "publish_phase": "parse_committed",
    }


def handle_extract_structure(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    """对已落盘 Markdown 仅重抽结构（toc/clauses/boq）。

    默认 light + 保留已有 scores/veto；quality 档额外整理概况。
    """
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="parse_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")

    payload = json.loads(job.payload_json or "{}")
    markdown_path = payload.get("markdown_path")
    quality_tier = payload.get("quality_tier") or "light"
    preserve_scores = payload.get("preserve_scores", True)
    refresh_scores = bool(payload.get("refresh_scores"))
    model_ref = payload.get("model_ref")
    if not markdown_path:
        raise ParseJobError("Job payload 缺少 markdown_path")

    files_root = Path(get_settings().FILES_ROOT)
    abs_path = files_root / markdown_path
    if not abs_path.is_file():
        raise ParseJobError(f"Markdown 文件缺失: {markdown_path}")

    text = abs_path.read_text(encoding="utf-8", errors="replace")
    structure = extract_structure_from_markdown(text, abs_path.name)
    structure = _enrich_after_heuristic(
        db,
        job=job,
        claim=claim,
        text=text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
        preserve_scores=preserve_scores,
        refresh_scores=refresh_scores,
        markdown_path=markdown_path,
    )
    resolve_meta = payload.get("model_resolve")
    if isinstance(resolve_meta, dict) and resolve_meta:
        quality = dict(structure.get("quality") or {})
        quality.update({k: v for k, v in resolve_meta.items() if v})
        structure["quality"] = quality

    _assert_publish(db, job, claim)
    parse_status = _publish_parse_result(
        db, project_id, structure, markdown_path=markdown_path, job=job, claim=claim
    )
    return {
        "project_id": project_id,
        "markdown_path": markdown_path,
        "section_count": structure["quality"].get("section_count", 0),
        "boq_chars": structure["quality"].get("boq_chars", 0),
        "score_count": len(structure.get("scores") or []),
        "title": (structure.get("overview") or {}).get("title"),
        "parse_status": parse_status,
        "formal_published": True,
        "publish_phase": "parse_committed",
    }


def handle_parse_mineru(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    from app.domains.jobs.fencing import resume_formal_result

    resumed = resume_formal_result(job, phase="parse_committed")
    if resumed is not None:
        return resumed

    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise ParseJobError("Job 缺少 project_id")
    if not user_id:
        raise ParseJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    source_file_id = payload.get("source_file_id")
    quality_tier = payload.get("quality_tier") or "quality"
    model_ref = payload.get("model_ref")
    if not source_file_id:
        raise ParseJobError("Job payload 缺少 source_file_id")

    source = db.get(SourceFile, source_file_id)
    if source is None or source.project_id != project_id:
        raise ParseJobError("源文件不存在或不属于该项目")

    settings = get_settings()
    mineru_row = SettingsAiRepository(db).get_mineru()
    if mineru_row is None or not mineru_row.token_enc:
        raise ParseJobError(
            "未配置 MinerU Token。请到「AI 设置」填写 Token，或改用 Markdown 上传 / 手动补录。",
            retryable=False,
        )

    try:
        token = decrypt_secret(mineru_row.token_enc, settings.credential_encryption_key)
    except Exception as exc:  # noqa: BLE001 — 解密失败转为可读错误
        raise ParseJobError("MinerU Token 解密失败，请重新保存 Token", retryable=False) from exc

    if not token.strip():
        raise ParseJobError(
            "MinerU Token 为空。请到「AI 设置」配置，或改用 Markdown 上传 / 手动补录。",
            retryable=False,
        )

    files_root = Path(settings.FILES_ROOT)
    abs_path = files_root / source.path
    if not abs_path.is_file():
        raise ParseJobError(f"源文件缺失: {source.path}")

    try:
        md_text = parse_document_to_markdown(
            token=token,
            file_path=abs_path,
            model_version=mineru_row.model_version or "pipeline",
        )
    except MineruError as exc:
        actor = db.get(User, user_id)
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            operation="mineru_parse",
            status="failed",
            error_code="mineru_error",
        )
        # 标记项目失败，便于前端展示兜底入口
        from app.domains.projects.models import Project

        project = db.get(Project, project_id)
        if project is not None:
            project.parse_status = ParseStatus.FAILED.value
            db.commit()
        raise ParseJobError(str(exc)) from exc

    actor = db.get(User, user_id)
    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        operation="mineru_parse",
        status="succeeded",
    )

    md_rel = f"projects/{project_id}/parse_mineru_{uuid4().hex[:8]}.md"
    atomic_publish_text(files_root, md_rel, md_text)
    from app.domains.parse.source_set import merge_addendum_markdown

    md_text = merge_addendum_markdown(db, project_id, files_root, md_text)
    atomic_publish_text(files_root, md_rel, md_text)

    structure = extract_structure_from_markdown(md_text, source.original_name)
    structure["quality"]["source"] = "mineru"
    structure = _enrich_after_heuristic(
        db,
        job=job,
        claim=claim,
        text=md_text,
        structure=structure,
        quality_tier=quality_tier,
        model_ref=model_ref,
        markdown_path=md_rel,
    )
    resolve_meta = payload.get("model_resolve")
    if isinstance(resolve_meta, dict) and resolve_meta:
        quality = dict(structure.get("quality") or {})
        quality.update({k: v for k, v in resolve_meta.items() if v})
        structure["quality"] = quality
    _assert_publish(db, job, claim)
    parse_status = _publish_parse_result(
        db, project_id, structure, markdown_path=md_rel, job=job, claim=claim
    )
    return {
        "project_id": project_id,
        "markdown_path": md_rel,
        "parse_status": parse_status,
        "formal_published": True,
        "publish_phase": "parse_committed",
    }
