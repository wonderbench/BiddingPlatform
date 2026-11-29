"""写作规划用例。"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from app.domains.admin.logging import record_activity
from app.domains.auth.models import User
from app.domains.auth.integration_tokens import integration_activity_detail
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.parse.models import ParseResult
from app.domains.plan.errors import (
    PlanBusyError,
    PlanDraftNotEditableError,
    PlanGenerateError,
    PlanNotFoundError,
    PlanNotReadyError,
    PlanValidationError,
    PlanVersionConflictError,
)
from app.domains.plan.models import WritingPlan
from app.domains.plan.repository import PlanRepository
from app.domains.plan.schemas import (
    PlanConfirmRequest,
    PlanGenerateRequest,
    PlanGenerateResponse,
    PlanPublic,
    PlanSaveRequest,
)
from app.domains.plan.truncate import truncate_plan_markdown
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import ProjectStep, advance_project_step

_PROGRESS_PLACEHOLDERS = frozenset(
    {
        "正在生成规划结构…",
        "（正在生成结构化规划章节…）",
    }
)


def _content_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _loads_meta(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _looks_like_progress(text: str, progress_message: str | None = None) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if t in _PROGRESS_PLACEHOLDERS:
        return True
    prog = (progress_message or "").strip()
    return bool(prog) and t == prog


def _draft_preview(meta: dict) -> str | None:
    """未发布草稿预览：优先 draft_md，其次 draft_raw；永不返回进度占位符。"""
    progress = meta.get("progress_message") if isinstance(meta.get("progress_message"), str) else None
    draft = meta.get("draft_md")
    if isinstance(draft, str) and draft.strip() and not _looks_like_progress(draft, progress):
        return draft
    raw = meta.get("draft_raw")
    if isinstance(raw, str) and raw.strip() and not _looks_like_progress(raw, progress):
        return raw
    return None


def _is_substantial_plan_content(text: str) -> bool:
    t = (text or "").strip()
    if len(t) <= 50:
        return False
    return not _looks_like_progress(t)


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
        # 占位与入队同一事务提交：入队失败时不留下无 Job 认领的「生成中」
        self._plans.upsert(row)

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

        if int(getattr(row, "revision", 1) or 1) != payload.expected_revision:
            raise PlanVersionConflictError()

        meta_pre = _loads_meta(row.meta_json)
        if bool(meta_pre.get("generating")):
            raise PlanBusyError()
        if not (payload.content_md or "").strip():
            raise PlanGenerateError("规划内容不能为空")

        incoming = (payload.content_md or "").strip()
        # 仅真有失败草稿时校验草稿版本；缺模型、未出稿即取消等失败无草稿，按正式版本保存
        has_failed_draft = bool(meta_pre.get("unpublished_draft"))
        # 失败草稿：先比原始输入与 preview hash，再截断
        if has_failed_draft:
            # 存在失败草稿时必须携带 expected_draft_revision，禁止省略绕过
            if payload.expected_draft_revision is None:
                raise PlanVersionConflictError()
            cur_draft_rev = int(meta_pre.get("draft_revision") or 0)
            if cur_draft_rev != int(payload.expected_draft_revision):
                raise PlanVersionConflictError()
            incoming_hash = _content_hash(incoming)
            stored_hash = meta_pre.get("draft_content_hash")
            preview = _draft_preview(meta_pre) or ""
            preview_hash = _content_hash(preview) if preview else None
            raw = meta_pre.get("draft_raw")
            raw_hash = (
                _content_hash(str(raw)[:200_000])
                if isinstance(raw, str) and raw.strip()
                else None
            )
            draft_md = meta_pre.get("draft_md")
            md_hash = (
                _content_hash(str(draft_md)[:200_000])
                if isinstance(draft_md, str) and draft_md.strip()
                else None
            )
            if stored_hash and incoming_hash == stored_hash:
                raise PlanDraftNotEditableError()
            if preview_hash and incoming_hash == preview_hash:
                raise PlanDraftNotEditableError()
            if raw_hash and incoming_hash == raw_hash:
                raise PlanDraftNotEditableError()
            if md_hash and incoming_hash == md_hash:
                raise PlanDraftNotEditableError()

        content, truncated = truncate_plan_markdown(incoming)
        # 正式化前：结构 + 篇幅门禁（防「改一字」绕过）
        if has_failed_draft:
            from app.domains.plan.validators import validate_plan_markdown

            validation = validate_plan_markdown(
                content,
                require_length=True,
                min_chars=1800,
                max_chars=4000,
            )
            if not validation.ok:
                raise PlanDraftNotEditableError(
                    "失败草稿须整理为有效规划后再保存："
                    + "；".join(validation.errors[:2])
                )

        meta = _loads_meta(row.meta_json)
        meta["truncated"] = truncated
        meta["generating"] = False
        # 用户保存即发布：清除失败态与未发布草稿标记
        meta.pop("draft_md", None)
        meta.pop("draft_raw", None)
        meta.pop("progress_message", None)
        meta.pop("fail_reason", None)
        meta.pop("unpublished_draft", None)
        meta.pop("draft_content_hash", None)
        meta.pop("draft_revision", None)
        meta["failed"] = False
        from app.domains.plan.validators import validate_plan_markdown

        validation = validate_plan_markdown(content, require_length=False)
        meta["plan_validation_ok"] = validation.ok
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
        previous_content = row.content_md or ""
        previous_meta_json = row.meta_json
        previous_confirmed = row.confirmed
        content_changed = previous_content != content
        row.content_md = content
        row.meta_json = json.dumps(meta, ensure_ascii=False)
        if payload.confirmed is not None:
            row.confirmed = payload.confirmed
        if (
            content_changed
            or previous_meta_json != row.meta_json
            or previous_confirmed != row.confirmed
        ):
            row.revision = int(getattr(row, "revision", 1) or 1) + 1

        self._plans.upsert(row)
        if project.current_step in (ProjectStep.DRAFT.value, ProjectStep.EXTRACT.value):
            project.current_step = ProjectStep.PLAN.value
        self._db.commit()
        saved = self._plans.get(project_id)
        assert saved is not None
        record_activity(
            self._db,
            action="plan.save",
            summary="保存写作规划草稿",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="writing_plan",
            resource_id=project_id,
            project_id=project_id,
            detail={
                **integration_activity_detail(user),
                "old_revision": payload.expected_revision,
                "new_revision": int(getattr(saved, "revision", 1) or 1),
                "content_hash": _content_hash(saved.content_md or ""),
                "content_chars": len(saved.content_md or ""),
            },
        )
        self._db.commit()
        return self._to_public(saved)

    def confirm_plan(
        self,
        user: User,
        project_id: str,
        payload: PlanConfirmRequest | None = None,
    ) -> PlanPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        row = self._plans.get(project_id)
        if row is None:
            raise PlanNotFoundError()

        meta = _loads_meta(row.meta_json)
        if bool(meta.get("generating")):
            raise PlanNotReadyError("规划正在生成，请稍后再确认")
        content = (row.content_md or "").strip()
        if not content:
            raise PlanNotReadyError("规划内容为空，请先生成或编辑后保存")
        # 失败未发布：正式稿为空时不得推进（草稿不得充当正式稿）
        if bool(meta.get("failed")) or bool(meta.get("unpublished_draft")):
            raise PlanNotReadyError("规划未完整发布，请编辑保存后再确认")

        from app.domains.plan.validators import validate_plan_markdown

        validation = validate_plan_markdown(content, require_length=False)
        override = bool(payload and payload.acknowledge_plan_override)
        if not validation.ok and not override:
            raise PlanValidationError(
                "规划结构不完整：" + "；".join(validation.errors[:3])
            )
        meta["plan_validation_ok"] = validation.ok
        if override and not validation.ok:
            meta["plan_override"] = True
            record_activity(
                self._db,
                action="plan.confirm_override",
                summary="人工覆盖规划结构校验",
                actor_user_id=user.id,
                actor_username=user.username,
                resource_type="writing_plan",
                resource_id=project_id,
                project_id=project_id,
                detail={"errors": list(validation.errors[:5])},
            )
        row.meta_json = json.dumps(meta, ensure_ascii=False)

        row.confirmed = True
        project.current_step = advance_project_step(project.current_step, ProjectStep.OUTLINE)
        self._db.commit()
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
        failed = bool(meta.get("failed"))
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
        # content_md 只返回正式稿；草稿走 draft_preview
        draft_preview = _draft_preview(meta)
        unpublished = bool(meta.get("unpublished_draft")) and bool(draft_preview)
        fail_reason = meta.get("fail_reason") if isinstance(meta.get("fail_reason"), str) else None
        draft_hash = (
            meta.get("draft_content_hash")
            if isinstance(meta.get("draft_content_hash"), str)
            else None
        )
        draft_revision = None
        if unpublished:
            raw_rev = meta.get("draft_revision")
            if isinstance(raw_rev, int) and raw_rev >= 1:
                draft_revision = raw_rev
            elif isinstance(raw_rev, str) and raw_rev.isdigit() and int(raw_rev) >= 1:
                draft_revision = int(raw_rev)
        return PlanPublic(
            project_id=row.project_id,
            content_md=row.content_md or "",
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
            failed=failed,
            fail_reason=fail_reason,
            unpublished_draft=unpublished,
            draft_preview=draft_preview if (generating or unpublished) else None,
            draft_content_hash=draft_hash if unpublished else None,
            draft_revision=draft_revision,
        )
