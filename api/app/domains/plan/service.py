"""写作规划用例。"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.parse.models import ParseResult
from app.domains.plan.errors import PlanGenerateError, PlanNotFoundError
from app.domains.plan.models import WritingPlan
from app.domains.plan.repository import PlanRepository
from app.domains.plan.schemas import (
    PlanGenerateRequest,
    PlanGenerateResponse,
    PlanPublic,
    PlanSaveRequest,
)
from app.domains.plan.truncate import truncate_plan_markdown
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, advance_project_step


def _loads_meta(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _sanitize_chapter_depths(raw: dict[str, int] | None) -> dict[str, int] | None:
    """仅保留 3–7 的分章深度；键截断防脏数据。"""
    if not raw:
        return None
    out: dict[str, int] = {}
    for key, val in raw.items():
        if not isinstance(key, str):
            continue
        try:
            level = int(val)
        except (TypeError, ValueError):
            continue
        if 3 <= level <= 7:
            out[key[:32]] = level
    return out or None


def _sanitize_catalog_chapters(raw: list[str] | None) -> list[str] | None:
    if not raw:
        return None
    out: list[str] = []
    for item in raw[:80]:
        if not isinstance(item, str):
            continue
        title = item.strip()[:200]
        if title:
            out.append(title)
    return out or None


class PlanService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._plans = PlanRepository(db)
        self._jobs = JobService(db)

    def generate(
        self,
        user: User,
        project_id: str,
        payload: PlanGenerateRequest,
    ) -> PlanGenerateResponse:
        project = assert_project_access(self._db, user, project_id, write=True)

        if self._db.get(ParseResult, project_id) is None:
            raise PlanGenerateError("建议先完成招文解析或手动补录后再生成规划；也可直接手动编写并保存")

        if project.current_step == ProjectStep.DRAFT.value:
            project.current_step = ProjectStep.PLAN.value

        # 认领 Job 前先占位：保留正式稿，失败时可恢复；前端靠 generating + 流式预览
        existing = self._plans.get(project_id)
        meta = _loads_meta(existing.meta_json if existing else None)
        meta["generating"] = True
        meta.pop("failed", None)
        if existing is not None and (existing.content_md or "").strip():
            meta["prior_content_md"] = existing.content_md
        row = existing or WritingPlan(
            project_id=project_id,
            content_md="",
            model_ref=None,
            confirmed=False,
        )
        # 不在此处清空 content_md：Worker 成功发布前正式稿保持可读
        row.confirmed = False
        row.meta_json = json.dumps(meta, ensure_ascii=False)
        self._plans.upsert(row)
        self._db.commit()

        job_payload: dict = {}
        if payload.model_ref:
            job_payload["model_ref"] = payload.model_ref
        from app.integrations.llm.prompts import build_prompt_snapshot

        job_payload["prompt_snapshot"] = build_prompt_snapshot(
            "plan.generate",
            biz_type=getattr(project, "biz_type", None),
            biz_subtype=getattr(project, "biz_subtype", None),
            biz_detail=getattr(project, "biz_detail", None),
        )
        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.GEN_PLAN.value,
                project_id=project_id,
                user_id=user.id,
                payload=job_payload,
            )
        )
        return PlanGenerateResponse(job_id=job.id)

    def get_plan(self, user: User, project_id: str) -> PlanPublic:
        assert_project_access(self._db, user, project_id, write=False)
        row = self._plans.get(project_id)
        if row is None:
            raise PlanNotFoundError()
        return self._to_public(row)

    def save_plan(
        self,
        user: User,
        project_id: str,
        payload: PlanSaveRequest,
    ) -> PlanPublic:
        project = assert_project_access(self._db, user, project_id, write=True)

        row = self._plans.get(project_id)
        if row is None:
            row = WritingPlan(
                project_id=project_id,
                content_md="",
                meta_json=None,
                model_ref=None,
                confirmed=False,
            )

        if (
            payload.expected_revision is not None
            and int(getattr(row, "revision", 1) or 1) != payload.expected_revision
        ):
            from app.domains.plan.errors import PlanVersionConflictError

            raise PlanVersionConflictError()

        meta_pre = _loads_meta(row.meta_json)
        if bool(meta_pre.get("generating")) and payload.content_md != (row.content_md or ""):
            from app.domains.plan.errors import PlanBusyError

            raise PlanBusyError()

        content, truncated = truncate_plan_markdown(payload.content_md)
        meta = _loads_meta(row.meta_json)
        meta["truncated"] = truncated
        meta["generating"] = False
        # 用户保存即发布：清除失败态与未发布草稿标记
        meta.pop("draft_md", None)
        meta.pop("fail_reason", None)
        meta.pop("unpublished_draft", None)
        meta["failed"] = False
        if payload.catalog_style:
            meta["catalog_style"] = payload.catalog_style
        if payload.catalog_level is not None:
            meta["catalog_level"] = payload.catalog_level
        if payload.chapter_depths is not None:
            cleaned = _sanitize_chapter_depths(payload.chapter_depths)
            if cleaned is not None:
                meta["chapter_depths"] = cleaned
            else:
                meta.pop("chapter_depths", None)
        if payload.catalog_chapters is not None:
            chapters = _sanitize_catalog_chapters(payload.catalog_chapters)
            if chapters is not None:
                meta["catalog_chapters"] = chapters
            else:
                meta.pop("catalog_chapters", None)
        content_changed = (row.content_md or "") != content
        row.content_md = content
        row.meta_json = json.dumps(meta, ensure_ascii=False)
        if payload.confirmed is not None:
            row.confirmed = payload.confirmed
        if content_changed:
            row.revision = int(getattr(row, "revision", 1) or 1) + 1

        self._plans.upsert(row)
        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value):
            project.current_step = ProjectStep.PLAN.value
        self._db.commit()
        saved = self._plans.get(project_id)
        assert saved is not None
        return self._to_public(saved)

    def confirm_plan(self, user: User, project_id: str) -> PlanPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        row = self._plans.get(project_id)
        if row is None:
            raise PlanNotFoundError()

        row.confirmed = True
        project.current_step = advance_project_step(project.current_step, ProjectStep.OUTLINE)
        self._db.commit()
        from app.domains.admin.logging import record_activity

        record_activity(
            self._db,
            action="plan.confirm",
            summary="确认规划并进入目录",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="writing_plan",
            resource_id=project_id,
            project_id=project_id,
        )
        self._db.commit()
        return self._to_public(row)

    @staticmethod
    def _to_public(row: WritingPlan) -> PlanPublic:
        generating = False
        truncated = False
        catalog_style = None
        catalog_level = None
        chapter_depths = None
        catalog_chapters = None
        word_length_mode = None
        segment_word_count = None
        meta = _loads_meta(row.meta_json)
        generating = bool(meta.get("generating"))
        truncated = bool(meta.get("truncated"))
        if isinstance(meta.get("catalog_style"), str):
            catalog_style = meta["catalog_style"]
        if isinstance(meta.get("catalog_level"), int):
            catalog_level = meta["catalog_level"]
        if isinstance(meta.get("chapter_depths"), dict):
            chapter_depths = _sanitize_chapter_depths(meta["chapter_depths"])
        if isinstance(meta.get("catalog_chapters"), list):
            catalog_chapters = _sanitize_catalog_chapters(
                [str(x) for x in meta["catalog_chapters"]]
            )
        if isinstance(meta.get("word_length_mode"), str):
            word_length_mode = meta["word_length_mode"]
        if isinstance(meta.get("segment_word_count"), int):
            segment_word_count = meta["segment_word_count"]
        # 生成中或失败保留的未发布草稿：优先展示 draft 预览
        preview = row.content_md
        draft = meta.get("draft_md")
        unpublished = bool(meta.get("unpublished_draft")) and isinstance(draft, str) and bool(draft.strip())
        fail_reason = meta.get("fail_reason") if isinstance(meta.get("fail_reason"), str) else None
        if generating and isinstance(draft, str) and draft:
            preview = draft
        elif unpublished:
            preview = draft
        return PlanPublic(
            project_id=row.project_id,
            content_md=preview,
            model_ref=row.model_ref,
            confirmed=row.confirmed,
            revision=int(getattr(row, "revision", 1) or 1),
            updated_at=row.updated_at,
            generating=generating,
            truncated=truncated,
            catalog_style=catalog_style,
            catalog_level=catalog_level,
            chapter_depths=chapter_depths,
            catalog_chapters=catalog_chapters,
            word_length_mode=word_length_mode,
            segment_word_count=segment_word_count,
            fail_reason=fail_reason,
            unpublished_draft=unpublished,
        )
