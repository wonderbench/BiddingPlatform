"""方案目录：确认后智能字数分配与推进（OutlineService 混入）。"""

from __future__ import annotations

import json


from app.domains.chapters.service import ChapterService
from app.domains.outline.errors import (
    OutlineGenerateError,
    OutlineNotFoundError,
)
from app.domains.outline.schemas import (
    OutlineNodeInput,
    OutlineNodePublic,
)
from app.domains.outline.word_length import (
    DEFAULT_SEGMENT_WORDS,
    leaf_nodes,
)
from app.domains.parse.models import ParseResult
from app.domains.plan.models import WritingPlan
from app.domains.projects.enums import ProjectStep, advance_project_step
from app.domains.projects.models import Project



class OutlineWordLengthMixin:
    def apply_smart_word_length_and_advance(
        self,
        project_id: str,
        *,
        user_id: str | None = None,
        job_id: str | None = None,
        claim=None,
    ) -> dict:
        """Worker：先算 draft_allocations，CAS 成功后再单事务落盘并写 alloc_committed。"""
        from app.domains.jobs.fencing import (
            LeaseLostError,
            job_already_formally_published,
            require_publish,
            write_publication_receipt,
        )
        from app.domains.jobs.models import Job
        from app.domains.outline.word_length import (
            apply_draft_word_allocations,
            draft_llm_gear_assignments,
            draft_smart_weight_gears,
        )
        from app.domains.outline.word_length_llm import assign_gears_via_llm

        project = self._db.get(Project, project_id)
        if project is None:
            raise OutlineGenerateError("项目不存在")
        job_row = self._db.get(Job, job_id) if job_id else None
        if job_row is not None and job_already_formally_published(
            job_row, phase="alloc_committed"
        ):
            from app.domains.jobs.fencing import read_job_result_dict

            existing = read_job_result_dict(job_row)
            return {
                "project_id": project_id,
                "leaf_count": existing.get("leaf_count"),
                "total_words": existing.get("total_words"),
                "used_llm": existing.get("used_llm"),
                "result_source": existing.get("result_source"),
                "formal_published": True,
                "publish_phase": "alloc_committed",
                "resumed_from": "alloc_committed",
            }

        flat = self._outline.list_flat(project_id)
        if not flat:
            raise OutlineNotFoundError()

        leaves = leaf_nodes(flat)
        score_points = self._score_points_map(project_id)
        assignments: dict[str, tuple[int, str]] = {}
        used_llm = False
        if user_id and job_row is not None and leaves:
            try:
                from app.domains.jobs.fencing import ExecutionClaim

                progress_claim = claim if claim is not None else ExecutionClaim.from_job(job_row)
                assignments = assign_gears_via_llm(
                    self._db,
                    job_row,
                    claim=progress_claim,
                    project_id=project_id,
                    user_id=user_id,
                    leaves=leaves,
                    score_points=score_points,
                    load_refs=self._outline.loads_score_refs,
                )
                used_llm = bool(assignments)
            except Exception:  # noqa: BLE001 — 整单降级为权重档
                logger = __import__("logging").getLogger(__name__)
                logger.exception("smart word-length LLM failed project=%s", project_id)
                assignments = {}

        if assignments:
            draft = draft_llm_gear_assignments(
                leaves, assignments, score_points=score_points
            )
            result_source = "llm"
        else:
            draft = draft_smart_weight_gears(leaves, score_points=score_points)
            result_source = "heuristic_fallback"
            if user_id and job_row is not None:
                from app.domains.admin.logging import record_usage
                from app.domains.auth.models import User

                actor = self._db.get(User, user_id)
                record_usage(
                    self._db,
                    user_id=user_id,
                    username=actor.username if actor else None,
                    project_id=project_id,
                    job_id=job_id,
                    operation="alloc_word_length",
                    status="succeeded",
                    fallback="heuristic_fallback",
                )

        # 正式落盘前 CAS；失败必须 rollback，禁止脏 target_words 带出
        if claim is not None and job_row is not None:
            try:
                require_publish(self._db, job_row, claim)
            except LeaseLostError:
                self._db.rollback()
                raise

        total = apply_draft_word_allocations(leaves, draft)
        if project.current_step not in (ProjectStep.WRITE.value, ProjectStep.EXPORT.value):
            project.current_step = advance_project_step(project.current_step, ProjectStep.WRITE)
        ChapterService(self._db).ensure_chapters_for_project(project_id)
        out = {
            "project_id": project_id,
            "leaf_count": len(leaves),
            "total_words": total,
            "used_llm": used_llm,
            "result_source": result_source,
            "draft_allocations": {
                nid: {"gear": gear, "basis": basis} for nid, (gear, basis) in draft.items()
            },
            "formal_published": True,
            "publish_phase": "alloc_committed",
        }
        if claim is not None and job_row is not None:
            write_publication_receipt(
                job_row,
                claim,
                phase="alloc_committed",
                extra=out,
            )
        self._db.commit()
        return out

    def _score_points_map(self, project_id: str) -> dict[str, float]:
        row = self._db.get(ParseResult, project_id)
        if row is None or not row.scores_json:
            return {}
        try:
            raw = json.loads(row.scores_json)
        except json.JSONDecodeError:
            return {}
        if not isinstance(raw, list):
            return {}
        out: dict[str, float] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "").strip()
            if not sid:
                continue
            try:
                pts = float(item.get("points") or 0)
            except (TypeError, ValueError):
                pts = 0.0
            out[sid] = pts
        return out

    def _persist_word_length_meta(
        self,
        project_id: str,
        *,
        mode: str,
        segment_word_count: int | None,
    ) -> None:
        """篇幅档写入 writing_plans.meta_json，供目录统计与写章顶栏同源。"""
        plan = self._db.get(WritingPlan, project_id)
        meta: dict = {}
        if plan and plan.meta_json:
            try:
                parsed = json.loads(plan.meta_json)
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                meta = {}
        meta["word_length_mode"] = mode
        if mode == "smart":
            meta["segment_word_count"] = DEFAULT_SEGMENT_WORDS
        else:
            meta["segment_word_count"] = (
                segment_word_count if segment_word_count and segment_word_count > 0 else DEFAULT_SEGMENT_WORDS
            )
        blob = json.dumps(meta, ensure_ascii=False)
        if plan is None:
            self._db.add(
                WritingPlan(
                    project_id=project_id,
                    content_md="",
                    meta_json=blob,
                    model_ref=None,
                    confirmed=False,
                )
            )
        else:
            plan.meta_json = blob

    def flatten_tree_for_save(self, nodes: list[OutlineNodePublic], parent_id: str | None = None) -> list[OutlineNodeInput]:
        out: list[OutlineNodeInput] = []
        for idx, node in enumerate(nodes):
            out.append(
                OutlineNodeInput(
                    id=node.id,
                    parent_id=parent_id,
                    title=node.title,
                    level=node.level,
                    target_words=node.target_words,
                    sort=node.sort if node.sort else idx,
                    score_refs=node.score_refs,
                    word_length_basis=node.word_length_basis,
                    write_meta=node.write_meta,
                )
            )
            if node.children:
                out.extend(self.flatten_tree_for_save(node.children, node.id))
        return out
