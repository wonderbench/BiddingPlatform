"""解析用例：启动 Job、读写结果、确认推进。"""

from __future__ import annotations

import json
import logging
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.files import atomic_publish_text, unlink_stored
from app.domains.auth.models import User
from app.domains.auth.integration_tokens import integration_activity_detail
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.admin.logging import record_activity
from app.domains.parse.enums import (
    FALLBACK_MODEL_ID,
    PARSE_MODEL_TIER_MODEL_IDS,
    ParseMode,
    ParseModelTier,
    ParseQualityTier,
    ParseStatus,
)
from app.domains.parse.errors import (
    LotLockedError,
    MarkdownOverwriteRejectedError,
    OverviewIncompleteError,
    ParseConfirmRequiredError,
    ParseIndustryIncompleteError,
    ParseResultNotFoundError,
    ParseStartError,
    ParseVersionConflictError,
)
from app.domains.parse.models import ParseResult
from app.domains.parse.repository import ParseRepository
from app.domains.parse.schemas import (
    FormatExistingTocRequest,
    FormatExistingTocResponse,
    ParseConfirmRequest,
    ParseResultPatchRequest,
    ParseResultPublic,
    ParseMarkdownPublic,
    ParseStartRequest,
    ParseStartResponse,
)
from app.domains.parse.score_items import has_usable_scores, normalize_score_items
from app.domains.projects.access import assert_project_access
from app.domains.projects.enums import (
    EngineeringIndustry,
    ProjectStep,
    SupervisionTestingSubtype,
    advance_project_step,
    industry_needs_confirmation,
)
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.sources.enums import SourceKind
from app.domains.sources.errors import SourceNotFoundError
from app.domains.sources.repository import SourceRepository

logger = logging.getLogger(__name__)


def resolve_parse_model_selection(
    db,
    user_id: str,
    model_tier: ParseModelTier | str | None,
) -> tuple[str | None, dict[str, str]]:
    """UI 档 → model_ref；缺目标型号时回退 flash / 用户默认，并返回解析说明。"""
    tier = (
        model_tier.value
        if isinstance(model_tier, ParseModelTier)
        else (model_tier or ParseModelTier.STANDARD.value)
    )
    requested = PARSE_MODEL_TIER_MODEL_IDS.get(tier, FALLBACK_MODEL_ID)
    repo = SettingsAiRepository(db)
    meta: dict[str, str] = {
        "model_tier": tier,
        "model_id_requested": requested,
    }
    ref = repo.find_model_ref_by_model_id(user_id, requested)
    if ref:
        meta["model_id_resolved"] = requested
        return ref, meta

    if requested != FALLBACK_MODEL_ID:
        flash_ref = repo.find_model_ref_by_model_id(user_id, FALLBACK_MODEL_ID)
        if flash_ref:
            meta["model_id_resolved"] = FALLBACK_MODEL_ID
            meta["model_fallback"] = f"{requested}->{FALLBACK_MODEL_ID}"
            return flash_ref, meta

    defaults = repo.get_defaults(user_id)
    default_ref = None
    if defaults:
        default_ref = defaults.plan_model_ref or defaults.write_model_ref
    if default_ref:
        meta["model_id_resolved"] = "user_default"
        meta["model_fallback"] = f"{requested}->user_default"
        return default_ref, meta

    meta["model_id_resolved"] = ""
    meta["model_fallback"] = f"{requested}->none"
    return None, meta


def _resolve_parse_model_ref(db, user_id: str, model_tier: ParseModelTier | str | None) -> str | None:
    ref, _meta = resolve_parse_model_selection(db, user_id, model_tier)
    return ref



class ParseService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._sources = SourceRepository(db)
        self._parse = ParseRepository(db)
        self._jobs = JobService(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def start_parse(
        self,
        user: User,
        project_id: str,
        payload: ParseStartRequest,
    ) -> ParseStartResponse:
        project = assert_project_access(self._db, user, project_id, write=True)

        source = self._resolve_source(project_id, payload)
        if payload.mode == ParseMode.MINERU:
            if source.kind != SourceKind.ORIGINAL.value:
                raise ParseStartError("MinerU 解析需要 original 原件")
            job_type = JobType.PARSE_MINERU.value
        else:
            if source.kind != SourceKind.MD.value:
                raise ParseStartError("Markdown 解析需要 md 源文件")
            job_type = JobType.PARSE_MARKDOWN.value

        project.parse_status = ParseStatus.PENDING.value
        if project.current_step == ProjectStep.DRAFT.value:
            project.current_step = ProjectStep.EXTRACT.value

        model_ref, model_meta = resolve_parse_model_selection(
            self._db, user.id, payload.model_tier
        )
        job = self._jobs.create_job(
            JobCreateInput(
                type=job_type,
                project_id=project_id,
                user_id=user.id,
                payload={
                    "source_file_id": source.id,
                    "quality_tier": payload.quality_tier.value,
                    "model_tier": payload.model_tier.value,
                    "model_ref": model_ref,
                    "model_resolve": model_meta,
                },
            )
        )
        return ParseStartResponse(
            job_id=job.id,
            job_type=job.type,
            parse_status=project.parse_status or ParseStatus.PENDING.value,
        )

    def start_re_extract_structure(
        self,
        user: User,
        project_id: str,
        *,
        quality_tier: ParseQualityTier = ParseQualityTier.LIGHT,
        model_tier: ParseModelTier = ParseModelTier.STANDARD,
        refresh_scores: bool = False,
    ) -> ParseStartResponse:
        """仅重抽结构；quality 档额外跑概况 LLM，默认 light 且保留评分。

        refresh_scores：丢弃旧评分并强制 quality，走多段评分抽取。
        """
        project = assert_project_access(self._db, user, project_id, write=True)
        row = self._parse.get(project_id)
        if row is None or not row.markdown_path:
            raise ParseStartError("尚无落盘 Markdown，无法仅重抽结构；请先完成解析或上传 MD")

        md_abs = self._files_root / row.markdown_path
        if not md_abs.is_file():
            raise ParseStartError(f"Markdown 文件缺失: {row.markdown_path}")

        tier = quality_tier
        preserve_scores = True
        if refresh_scores:
            preserve_scores = False
            tier = ParseQualityTier.QUALITY

        project.parse_status = ParseStatus.PENDING.value
        model_ref, model_meta = resolve_parse_model_selection(self._db, user.id, model_tier)
        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.EXTRACT_STRUCTURE.value,
                project_id=project_id,
                user_id=user.id,
                payload={
                    "markdown_path": row.markdown_path,
                    "quality_tier": tier.value,
                    "preserve_scores": preserve_scores,
                    "refresh_scores": refresh_scores,
                    "model_tier": model_tier.value,
                    "model_ref": model_ref,
                    "model_resolve": model_meta,
                },
            )
        )
        return ParseStartResponse(
            job_id=job.id,
            job_type=job.type,
            parse_status=project.parse_status or ParseStatus.PENDING.value,
        )

    def format_existing_toc(
        self,
        user: User,
        project_id: str,
        payload: FormatExistingTocRequest,
    ) -> FormatExistingTocResponse:
        """粘贴文本智能提取为已有目录（项目作用域鉴权）。"""
        assert_project_access(self._db, user, project_id, write=True)
        from app.domains.parse.toc_format import format_existing_toc

        result = format_existing_toc(
            self._db,
            user_id=user.id,
            text=payload.text,
            model_tier=payload.model_tier,
            project_id=project_id,
        )
        self._db.commit()
        return FormatExistingTocResponse(
            toc=list(result.get("toc") or []),
            markdown=str(result.get("markdown") or ""),
            source=str(result.get("source") or "empty"),
            model_id=result.get("model_id"),
            note=result.get("note"),
            model_resolve=result.get("model_resolve"),
        )

    def get_result(self, user: User, project_id: str) -> ParseResultPublic:
        assert_project_access(self._db, user, project_id, write=False)
        row = self._parse.get(project_id)
        if row is None:
            raise ParseResultNotFoundError()
        return self._to_public(row)

    def patch_result(
        self,
        user: User,
        project_id: str,
        payload: ParseResultPatchRequest,
    ) -> ParseResultPublic:
        project = assert_project_access(self._db, user, project_id, write=True)

        data = payload.model_dump(exclude_unset=True)
        relock_lot = bool(data.pop("relock_lot", False))
        row = self._parse.get(project_id)
        if row is None:
            row = ParseResult(
                project_id=project_id,
                overview_json="{}",
                scores_json="[]",
                veto_json="[]",
                quality_json="{}",
                markdown_path=None,
            )
        elif int(getattr(row, "revision", 1) or 1) != payload.expected_revision:
            raise ParseVersionConflictError()

        old_revision = int(getattr(row, "revision", 1) or 1)

        if "overview" in data:
            ov = data["overview"]
            if isinstance(ov, dict):
                # 字段级合并：保留库内 facts / missing_fields / summary_source 等，
                # 避免前端重建 payload 时整体抹掉解析元数据
                existing_ov = self._loads(row.overview_json, {})
                if not isinstance(existing_ov, dict):
                    existing_ov = {}
                merged_ov = dict(existing_ov)
                merged_ov.update(ov)
                for keep in (
                    "facts",
                    "missing_fields",
                    "summary_source",
                    "procurement_scope",
                    "tech_dir",
                    "tech_dir_source",
                    "lots",
                    "lot_rules",
                    "summary_user_edited",
                    "lot_locked",
                    "selected_lot_id",
                ):
                    if keep not in ov and keep in existing_ov:
                        merged_ov[keep] = existing_ov[keep]
                # 仅当概况正文相对旧值实质变化时冻结；进规划等无编辑 PATCH 不置位
                if "summary" in ov:
                    old_sum = str(existing_ov.get("summary") or "").strip()
                    new_sum = str(ov.get("summary") or "").strip()
                    if new_sum != old_sum:
                        merged_ov["summary_user_edited"] = True
                old_sel = existing_ov.get("selected_lot_id")
                new_sel = merged_ov.get("selected_lot_id")
                if existing_ov.get("lot_locked") and old_sel != new_sel:
                    if not relock_lot:
                        raise LotLockedError()
                    from app.domains.projects.rollback import ProjectRollbackService
                    from app.domains.projects.schemas import ProjectRollbackRequest

                    ProjectRollbackService(self._db).rollback(
                        user,
                        project_id,
                        ProjectRollbackRequest(to="extract"),
                        commit=False,
                    )
                    merged_ov["lot_locked"] = False
                data["overview"] = merged_ov
            row.overview_json = json.dumps(data["overview"], ensure_ascii=False)
        if "scores" in data:
            # 写入前归一化；若前端未带 category/section，从旧行按 id/name 回填
            incoming = data["scores"] if isinstance(data["scores"], list) else []
            old_scores = self._loads(row.scores_json, [])
            old_by_id = {
                str(x.get("id")): x
                for x in (old_scores if isinstance(old_scores, list) else [])
                if isinstance(x, dict) and x.get("id")
            }
            old_by_name = {
                str(x.get("name") or "").strip(): x
                for x in (old_scores if isinstance(old_scores, list) else [])
                if isinstance(x, dict) and str(x.get("name") or "").strip()
            }
            enriched: list[Any] = []
            for item in incoming:
                if not isinstance(item, dict):
                    enriched.append(item)
                    continue
                row_item = dict(item)
                prev = old_by_id.get(str(row_item.get("id") or "")) or old_by_name.get(
                    str(row_item.get("name") or "").strip()
                )
                if prev:
                    for k in ("category", "section", "confidence"):
                        if row_item.get(k) in (None, "") and prev.get(k) not in (None, ""):
                            row_item[k] = prev[k]
                enriched.append(row_item)
            normalized = normalize_score_items(enriched, default_source="manual")
            row.scores_json = json.dumps(normalized, ensure_ascii=False)
            existing_q = self._loads(row.quality_json, {})
            if not isinstance(existing_q, dict):
                existing_q = {}
            existing_q["scores_user_edited"] = True
            row.quality_json = json.dumps(existing_q, ensure_ascii=False)
        if "veto" in data:
            # 否决项复用同一形状（name/detail），便于前端表格
            normalized_veto = normalize_score_items(data["veto"], default_source="manual")
            row.veto_json = json.dumps(normalized_veto, ensure_ascii=False)
        if "quality" in data:
            # 合并 quality；source 由服务端按解析来源维护，拒绝前端伪造
            existing_q = self._loads(row.quality_json, {})
            if not isinstance(existing_q, dict):
                existing_q = {}
            incoming_q = data["quality"] if isinstance(data["quality"], dict) else {}
            incoming_q = {k: v for k, v in incoming_q.items() if k != "source"}
            existing_q.update(incoming_q)
            row.quality_json = json.dumps(existing_q, ensure_ascii=False)
        if "boq" in data:
            row.boq_text = data["boq"]
        if "boq_items" in data:
            items = data["boq_items"]
            row.boq_items_json = (
                json.dumps(items, ensure_ascii=False) if items is not None else None
            )

        wrote_manual_md = False
        old_manual_rel: str | None = None
        new_md_rel: str | None = None
        if "markdown_text" in data and data["markdown_text"] is not None:
            # 非手工来源已有完整 MD 时拒绝覆盖（概况摘要不得写成招文正文）
            quality_pre = self._loads(row.quality_json, {})
            if not isinstance(quality_pre, dict):
                quality_pre = {}
            src = str(quality_pre.get("source") or "").strip().lower()
            if row.markdown_path and src and src != "manual":
                raise MarkdownOverwriteRejectedError()
            old_manual_rel = str(row.markdown_path) if row.markdown_path else None
            new_md_rel = self._write_manual_markdown(project_id, data["markdown_text"])
            row.markdown_path = new_md_rel
            wrote_manual_md = True
            quality_pre["source"] = "manual"
            row.quality_json = json.dumps(quality_pre, ensure_ascii=False)

        self._parse.upsert(row)
        # 仅手工补录 Markdown 时改 parse_status；普通概况/评分 PATCH 不覆盖 MinerU/MD 来源
        if wrote_manual_md:
            project.parse_status = ParseStatus.MANUAL.value
        self._db.commit()
        if (
            old_manual_rel
            and new_md_rel
            and old_manual_rel != new_md_rel
            and "/parse_manual_" in old_manual_rel
            and old_manual_rel.startswith(f"projects/{project_id}/")
        ):
            try:
                unlink_stored(self._files_root, old_manual_rel)
            except OSError:
                logger.warning("清理旧手工 Markdown 失败 path=%s", old_manual_rel)
        saved = self._parse.get(project_id)
        assert saved is not None
        content_hash = sha256(
            json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        record_activity(
            self._db,
            action="parse.patch",
            summary="保存解析草稿",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="parse_result",
            resource_id=project_id,
            project_id=project_id,
            detail={
                **integration_activity_detail(user),
                "old_revision": old_revision,
                "new_revision": int(getattr(saved, "revision", 1) or 1),
                "content_hash": content_hash,
                "fields": sorted(key for key in data if key != "expected_revision"),
                "markdown_chars": len(str(data.get("markdown_text") or "")),
            },
        )
        self._db.commit()
        return self._to_public(saved)

    def get_markdown(
        self,
        user: User,
        project_id: str,
        *,
        cursor: int = 0,
        max_chars: int = 50_000,
    ) -> ParseMarkdownPublic:
        """按项目授权读取当前解析 Markdown；不把文件路径暴露给客户端。"""
        assert_project_access(self._db, user, project_id, write=False)
        row = self._parse.get(project_id)
        if row is None or not row.markdown_path:
            raise ParseResultNotFoundError()
        path = self._files_root / row.markdown_path
        if not path.is_file():
            raise ParseStartError("解析 Markdown 文件缺失")
        text = path.read_text(encoding="utf-8", errors="replace")
        start = max(0, cursor)
        end = min(len(text), start + max(1, min(max_chars, 200_000)))
        return ParseMarkdownPublic(
            project_id=project_id,
            content_md=text[start:end],
            next_cursor=end if end < len(text) else None,
            total_chars=len(text),
        )

    def confirm_result(
        self,
        user: User,
        project_id: str,
        payload: ParseConfirmRequest | None = None,
    ) -> ParseResultPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        row = self._parse.get(project_id)
        if row is None:
            raise ParseResultNotFoundError()

        ack = bool(payload and payload.acknowledge_empty_scores)
        ack_low = bool(payload and payload.acknowledge_low_confidence)
        overview = self._loads(row.overview_json, {})
        if not isinstance(overview, dict):
            overview = {}
        title = str(overview.get("title") or "").strip()
        summary = str(overview.get("summary") or "").strip()
        if not title or not summary:
            raise OverviewIncompleteError()
        self._assert_industry_ready(project)

        scores = self._loads(row.scores_json, [])
        needed: list[str] = []
        empty_scores = not has_usable_scores(scores)
        if empty_scores and not ack:
            needed.append("empty_scores")

        # 低置信废标/否决项须二次确认（查 veto_json；confidence 缺失则跳过该项）
        veto = self._loads(row.veto_json, [])
        low_ids: list[str] = []
        for item in normalize_score_items(veto):
            if not isinstance(item, dict):
                continue
            conf = item.get("confidence")
            if conf is None:
                continue
            try:
                conf_f = float(conf)
            except (TypeError, ValueError):
                continue
            if conf_f < 0.5:
                sid = str(item.get("id") or "").strip()
                if sid:
                    low_ids.append(sid)
        if low_ids and not ack_low:
            needed.append("low_confidence")
        if needed:
            raise ParseConfirmRequiredError(needed)

        if empty_scores and ack:
            record_activity(
                self._db,
                action="parse.confirm_empty_scores",
                summary="评分标准为空，用户确认按自建目录写作",
                actor_user_id=user.id,
                actor_username=user.username,
                resource_type="parse_result",
                resource_id=project_id,
                project_id=project_id,
                detail={"acknowledge_empty_scores": True},
            )
        if low_ids and ack_low:
            record_activity(
                self._db,
                action="parse.confirm_low_confidence",
                summary="用户确认低置信废标/否决项后继续",
                actor_user_id=user.id,
                actor_username=user.username,
                resource_type="parse_result",
                resource_id=project_id,
                project_id=project_id,
                detail={"low_confidence_veto_ids": low_ids},
            )

        record_activity(
            self._db,
            action="parse.confirm",
            summary="确认解析结果并进入规划",
            actor_user_id=user.id,
            actor_username=user.username,
            resource_type="parse_result",
            resource_id=project_id,
            project_id=project_id,
        )

        # 确认后推进到规划；partial 保持 partial，仅记用户已确认
        project.current_step = advance_project_step(project.current_step, ProjectStep.PLAN)
        quality = self._loads(row.quality_json, {})
        if not isinstance(quality, dict):
            quality = {}
        completeness = str(quality.get("completeness") or "").strip().lower()
        if completeness == "partial" or project.parse_status == ParseStatus.PARTIAL.value:
            # 不升格为 succeeded，标记用户已知晓并确认 partial
            project.parse_status = ParseStatus.PARTIAL.value
            quality["user_confirmed"] = True
            quality["user_confirmed_partial"] = True
            row.quality_json = json.dumps(quality, ensure_ascii=False)
            overview = self._loads(row.overview_json, {})
            if isinstance(overview, dict):
                overview["user_confirmed"] = True
                row.overview_json = json.dumps(overview, ensure_ascii=False)
        elif project.parse_status in (
            None,
            ParseStatus.PENDING.value,
            ParseStatus.RUNNING.value,
        ):
            project.parse_status = ParseStatus.SUCCEEDED.value
        # 确认后锁定标段；更换必须回退解析步
        overview = self._loads(row.overview_json, {})
        if not isinstance(overview, dict):
            overview = {}
        overview["lot_locked"] = True
        row.overview_json = json.dumps(overview, ensure_ascii=False)
        from app.domains.projects.facts_service import bootstrap_facts_from_overview

        bootstrap_facts_from_overview(self._db, project_id, overview, confirm=True)
        self._db.commit()
        return self._to_public(row)

    @staticmethod
    def _assert_industry_ready(project) -> None:
        """确认前校验用户确认的工程类别完备（非 overview 建议值）。"""
        biz = (project.biz_type or "").strip()
        if industry_needs_confirmation(biz):
            raise ParseIndustryIncompleteError(
                "工程类别待确认（含历史「工程」等泛词），请先选择合法类别"
            )
        if biz == EngineeringIndustry.OTHER.value:
            if not (project.biz_detail or "").strip():
                raise ParseIndustryIncompleteError(
                    "选择「其他」时须填写具体工程/服务类别后再进入规划"
                )
            return
        if biz == EngineeringIndustry.SUPERVISION_TESTING.value:
            subtype = (project.biz_subtype or "").strip()
            if not subtype:
                raise ParseIndustryIncompleteError("选择「监理检测」时须确认子型后再进入规划")
            legal = {s.value for s in SupervisionTestingSubtype}
            if subtype not in legal:
                raise ParseIndustryIncompleteError("监理检测子型无效，请重新选择")

    def _resolve_source(self, project_id: str, payload: ParseStartRequest):
        if payload.source_file_id:
            source = self._sources.get_by_id_for_project(payload.source_file_id, project_id)
            if source is None:
                raise SourceNotFoundError()
            return source

        kind = SourceKind.ORIGINAL if payload.mode == ParseMode.MINERU else SourceKind.MD
        files = [s for s in self._sources.list_by_project(project_id) if s.kind == kind.value]
        if not files:
            raise ParseStartError(f"请先上传 {kind.value} 源文件")
        return files[0]

    def _write_manual_markdown(self, project_id: str, text: str) -> str:
        # 先原子写入新文件，DB 提交成功后再删旧文件
        rel = f"projects/{project_id}/parse_manual_{uuid4().hex[:8]}.md"
        atomic_publish_text(self._files_root, rel, text)
        return rel

    @staticmethod
    def _loads(raw: str, default: Any) -> Any:
        try:
            return json.loads(raw) if raw else default
        except json.JSONDecodeError:
            return default

    def _to_public(self, row: ParseResult) -> ParseResultPublic:
        raw_scores = self._loads(row.scores_json, [])
        raw_veto = self._loads(row.veto_json, [])
        raw_items = self._loads(row.boq_items_json or "null", None)
        if not isinstance(raw_items, list):
            raw_items = None
        return ParseResultPublic(
            project_id=row.project_id,
            overview=self._loads(row.overview_json, {}),
            # 读出时也归一化，兼容库内历史 {text} 数据
            scores=normalize_score_items(raw_scores),
            veto=normalize_score_items(raw_veto),
            quality=self._loads(row.quality_json, {}),
            boq=row.boq_text,
            boq_items=raw_items,
            revision=int(getattr(row, "revision", 1) or 1),
            updated_at=row.updated_at,
        )


def upsert_parse_result(
    db: Session,
    project_id: str,
    *,
    overview: Any,
    scores: Any,
    veto: Any,
    quality: Any,
    markdown_path: str | None,
    parse_status: str,
    boq: str | None = None,
    boq_items: list | None = None,
    commit: bool = True,
) -> None:
    """Worker 写入解析结果并更新项目 parse_status。"""
    from app.domains.projects.models import Project

    repo = ParseRepository(db)
    row = ParseResult(
        project_id=project_id,
        overview_json=json.dumps(overview, ensure_ascii=False),
        scores_json=json.dumps(normalize_score_items(scores, default_source="auto"), ensure_ascii=False),
        veto_json=json.dumps(normalize_score_items(veto, default_source="auto"), ensure_ascii=False),
        quality_json=json.dumps(quality, ensure_ascii=False),
        boq_text=boq,
        boq_items_json=(
            json.dumps(boq_items, ensure_ascii=False) if boq_items is not None else None
        ),
        markdown_path=markdown_path,
    )
    repo.upsert(row)
    project = db.get(Project, project_id)
    if project is not None:
        project.parse_status = parse_status
    if commit:
        db.commit()
    else:
        db.flush()
