"""篇幅分配与 Step3 流水线 Job 处理器。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim, LeaseLostError, require_publish
from app.domains.outline.errors import OutlineGenerateError, OutlineNotFoundError
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.service import OutlineService

from app.domains.outline.handlers.common import (
    _checkpoint,
    _raise_if_cancelled,
    _read_job_result_dict,
    logger,
    OutlineJobError,
)
from app.domains.outline.handlers.directions import handle_gen_outline_directions
from app.domains.outline.handlers.drafts import (
    _directions_from_drafts,
    _draft_directions_all_structured,
    _drafts_from_dicts,
    _nodes_from_drafts,
    _outline_drafts_cover_chapters,
)
from app.domains.outline.handlers.tree import handle_gen_outline


def handle_alloc_word_length(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    """智能篇幅：draft → CAS → 单事务落盘；已 alloc_committed 则只收口。"""
    from app.domains.jobs.fencing import job_already_formally_published, read_job_result_dict

    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if job_already_formally_published(job, phase="alloc_committed"):
        existing = read_job_result_dict(job)
        return {
            **{k: v for k, v in existing.items() if k != "partial"},
            "formal_published": True,
            "publish_phase": "alloc_committed",
            "resumed_from": "alloc_committed",
        }
    _raise_if_cancelled(db, job)
    try:
        out = OutlineService(db).apply_smart_word_length_and_advance(
            project_id,
            user_id=user_id,
            job_id=job.id,
            claim=claim,
        )
        out["formal_published"] = True
        return out
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except OutlineNotFoundError as exc:
        raise OutlineJobError(exc.message) from exc
    except OutlineGenerateError as exc:
        raise OutlineJobError(exc.message) from exc


def handle_gen_outline_pipeline(db: Session, job: Job, claim: ExecutionClaim) -> dict:
    """Step3 流水线：方向草稿 → 目录草稿 → 单事务发布；不改写 job.payload_json。"""
    payload = json.loads(job.payload_json or "{}")
    include_alloc = bool(payload.get("include_alloc"))
    payload_frozen = dict(payload)

    def _stage(name: str, **extra: object) -> None:
        _checkpoint(
            db, job, claim, pipeline_stage=name, stream="outline_pipeline", **extra
        )

    # 已正式发布树：跳过 LLM，仅补 alloc 或直接成功
    existing = _read_job_result_dict(job)
    if existing.get("publish_phase") in ("tree_committed", "alloc_committed"):
        result = {
            **{k: v for k, v in existing.items() if k != "partial"},
            "pipeline": True,
            "formal_published": True,
            "resumed_from": existing.get("publish_phase"),
        }
        if (
            existing.get("publish_phase") == "tree_committed"
            and include_alloc
            and "alloc" not in existing
        ):
            _stage("alloc")
            alloc_result = handle_alloc_word_length(db, job, claim)
            result["alloc"] = alloc_result
            result["pipeline_stage"] = "alloc"
            result["publish_phase"] = "alloc_committed"
            try:
                require_publish(db, job, claim)
                from app.domains.jobs.progress import merge_terminal_result

                db.refresh(job)
                job.result_json = json.dumps(
                    merge_terminal_result(
                        job,
                        {
                            "alloc": alloc_result,
                            "pipeline_stage": "alloc",
                            "publish_phase": "alloc_committed",
                            "formal_published": True,
                            "partial": False,
                        },
                    ),
                    ensure_ascii=False,
                )
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
        return result

    prior_dirs = existing.get("draft_directions")
    prior_dir_list = prior_dirs if isinstance(prior_dirs, list) else []
    # Job 重试：方向已齐则跳过方向 LLM，避免「目录还在、方向又重头生成」
    if _draft_directions_all_structured(prior_dir_list) and (
        existing.get("pipeline_stage") == "tree"
        or existing.get("phase") == "directions_ready"
    ):
        draft_dirs = prior_dir_list
        directions_result = {
            "project_id": job.project_id,
            "count": len(draft_dirs),
            "structured_count": len(draft_dirs),
            "draft_directions": draft_dirs,
            "resumed_from": "draft_directions",
        }
        logger.info(
            "pipeline skip directions resume project=%s count=%s",
            job.project_id,
            len(draft_dirs),
        )
    else:
        # 重跑方向时清掉旧 draft_nodes，避免右侧仍展示上次未完成/已完成树预览
        _stage("directions", draft_nodes=[])
        dirs_snap = payload_frozen.get("directions_prompt_snapshot")
        directions_result = handle_gen_outline_directions(
            db,
            job,
            claim,
            publish=False,
            prompt_snapshot_override=dirs_snap if isinstance(dirs_snap, dict) else None,
        )
        draft_dirs = directions_result.get("draft_directions") or []
    _raise_if_cancelled(db, job)

    tree_snap = payload_frozen.get("prompt_snapshot")
    prior_tree = existing.get("draft_nodes")
    prior_tree_list = prior_tree if isinstance(prior_tree, list) else []
    catalog_titles = payload_frozen.get("chapter_titles")
    catalog_for_cover = (
        [str(x).strip() for x in catalog_titles if str(x).strip()]
        if isinstance(catalog_titles, list)
        else []
    )
    # 目录草稿已齐（含 Job 重试停在 tree_ready）：跳过树 LLM
    if (
        existing.get("phase") == "tree_ready"
        or (
            existing.get("pipeline_stage") == "tree"
            and catalog_for_cover
            and _outline_drafts_cover_chapters(prior_tree_list, catalog_for_cover)
        )
    ) and prior_tree_list:
        outline_result = {
            "project_id": job.project_id,
            "node_count": len(prior_tree_list),
            "draft_nodes": prior_tree_list,
            "resumed_from": "draft_nodes",
        }
        logger.info(
            "pipeline skip outline tree resume project=%s nodes=%s",
            job.project_id,
            len(prior_tree_list),
        )
    else:
        _stage("tree")
        outline_result = handle_gen_outline(
            db,
            job,
            claim,
            publish=False,
            prompt_snapshot_override=tree_snap if isinstance(tree_snap, dict) else None,
            draft_directions=draft_dirs if isinstance(draft_dirs, list) else None,
        )
    _raise_if_cancelled(db, job)

    project_id = job.project_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    repo = OutlineRepository(db)
    dir_objs = _drafts_from_dicts(draft_dirs if isinstance(draft_dirs, list) else [])
    node_drafts = outline_result.get("draft_nodes") or []
    nodes = _nodes_from_drafts(project_id, node_drafts if isinstance(node_drafts, list) else [])
    if not dir_objs:
        raise OutlineJobError("流水线缺少编写方向草稿")
    if not nodes:
        raise OutlineJobError("流水线缺少目录草稿")

    try:
        require_publish(db, job, claim)
        # coverage 在 commit 后尽力写入；publish_phase 必须与正式树同事务
        phase_payload = {
            "pipeline": True,
            "pipeline_stage": "tree",
            "directions": {
                k: v for k, v in directions_result.items() if k != "draft_directions"
            },
            "outline": {k: v for k, v in outline_result.items() if k != "draft_nodes"},
            "project_id": project_id,
            "node_count": outline_result.get("node_count"),
            "formal_published": True,
            "publish_phase": "tree_committed",
            "partial": False,
        }
        with db.begin_nested():
            repo.replace_directions(project_id, _directions_from_drafts(project_id, dir_objs))
            repo.replace_all(project_id, nodes)
            # 与正式稿同事务写入恢复标记（禁止仅靠事后 progress）
            from app.domains.jobs.progress import merge_terminal_result

            db.refresh(job)
            merged_phase = merge_terminal_result(job, phase_payload)
            job.result_json = json.dumps(merged_phase, ensure_ascii=False)
        db.commit()
    except LeaseLostError as exc:
        db.rollback()
        raise OutlineJobError(exc.message) from exc
    except Exception:
        db.rollback()
        raise

    from app.domains.outline.score_coverage import compute_score_coverage

    try:
        coverage = compute_score_coverage(db, project_id)
        cov = coverage.to_dict()
    except Exception:  # noqa: BLE001 — coverage 失败不回滚已发布正式稿
        cov = {}
    outline_public = {
        k: v
        for k, v in outline_result.items()
        if k != "draft_nodes"
    }
    outline_public.update(cov)
    result: dict = {
        "pipeline": True,
        "pipeline_stage": "tree",
        "directions": {k: v for k, v in directions_result.items() if k != "draft_directions"},
        "outline": outline_public,
        "project_id": project_id,
        "node_count": outline_result.get("node_count"),
        **cov,
        "coverage_report": {
            "score_coverage": cov.get("score_coverage"),
            "scheme_coverage": cov.get("scheme_coverage"),
            "leaf_inherited_coverage": cov.get("leaf_inherited_coverage"),
            "leaf_direct_mapped": cov.get("leaf_direct_mapped"),
            "leaf_inherited_mapped": cov.get("leaf_inherited_mapped"),
            "unmapped_score_ids": cov.get("unmapped_score_ids"),
            "leaf_unmapped_ids": cov.get("leaf_unmapped_ids"),
            "hint": (
                "技术评分项映射或叶章节评分依据偏低，请人工核对"
                if (
                    float(cov.get("scheme_coverage") or 1) < 0.7
                    or float(
                        cov.get("leaf_with_refs_ratio")
                        or cov.get("leaf_inherited_coverage")
                        or 1
                    )
                    < 0.7
                )
                else None
            ),
        },
        "formal_published": True,
        "publish_phase": "tree_committed",
    }
    # 尽力刷新快照（含 coverage）；失败不影响已持久化的 tree_committed
    try:
        _checkpoint(
            db,
            job,
            claim,
            **{k: v for k, v in result.items() if k not in ("partial",)},
        )
    except Exception:  # noqa: BLE001
        pass

    if include_alloc:
        _stage("alloc")
        alloc_result = handle_alloc_word_length(db, job, claim)
        result["alloc"] = alloc_result
        result["pipeline_stage"] = "alloc"
        result["publish_phase"] = "alloc_committed"
        try:
            require_publish(db, job, claim)
            from app.domains.jobs.progress import merge_terminal_result

            db.refresh(job)
            job.result_json = json.dumps(
                merge_terminal_result(job, {
                    "alloc": alloc_result,
                    "pipeline_stage": "alloc",
                    "publish_phase": "alloc_committed",
                    "formal_published": True,
                    "partial": False,
                }),
                ensure_ascii=False,
            )
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    return result
