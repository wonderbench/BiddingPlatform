"""标书质检用例。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.files import atomic_publish_text
from app.domains.audit.access import assert_audit_project_access
from app.domains.audit.enums import (
    AuditFindingStatus,
    AuditProjectStatus,
)
from app.domains.audit.errors import AuditStateError
from app.domains.audit.models import AuditFinding, AuditProject
from app.domains.audit.repository import AuditRepository
from app.domains.audit.schemas import (
    AuditFindingPublic,
    AuditFindingUpdateRequest,
    AuditFrameworkConfirmRequest,
    AuditFrameworkUpdateRequest,
    AuditProjectCreateRequest,
    AuditProjectPublic,
    AuditReportPublic,
)
from app.domains.admin.logging import record_activity
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository
from app.domains.chapters.repository import ChapterRepository
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput
from app.domains.jobs.service import JobService
from app.domains.outline.repository import OutlineRepository
from app.domains.parse.models import ParseResult
from app.domains.projects.access import assert_project_access
from app.domains.audit.service_scan import AuditScanMixin
from app.domains.audit.service_upload import MAX_UPLOAD_BYTES, AuditUploadMixin  # noqa: F401


class AuditService(AuditScanMixin, AuditUploadMixin):
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = AuditRepository(db)
        self._users = UserRepository(db)
        self._jobs = JobService(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def list_projects(self, user: User) -> list[AuditProjectPublic]:
        if user.role in (UserRole.ADMIN.value, UserRole.VIEWER.value):
            rows = self._repo.list_all()
        else:
            rows = self._repo.list_by_user(user.id)
        return [self._to_public(row) for row in rows]

    def create_project(
        self,
        user: User,
        payload: AuditProjectCreateRequest,
    ) -> AuditProjectPublic:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()
        name = (payload.name or "未命名质检项目").strip()[:255] or "未命名质检项目"
        row = AuditProject(
            id=str(uuid4()),
            user_id=user.id,
            name=name,
            status=AuditProjectStatus.DRAFT.value,
            step=0,
        )
        self._repo.add_project(row)
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def create_from_writing(self, user: User, writing_project_id: str) -> AuditProjectPublic:
        """从写标项目深链创建质检：招文 Markdown 文本引用，投标稿组装为 MD。"""
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()

        writing = assert_project_access(self._db, user, writing_project_id, write=False)

        parse_row = self._db.get(ParseResult, writing_project_id)
        md_rel = (parse_row.markdown_path if parse_row else None) or ""
        if not md_rel.strip():
            raise AuditStateError("写标项目尚无可用的招文 Markdown，请先完成解析确认")
        md_abs = self._files_root / md_rel
        if not md_abs.is_file():
            raise AuditStateError("招文 Markdown 文件缺失，请先完成解析或重新上传")

        chapters = ChapterRepository(self._db).list_for_project(writing_project_id)
        if not any((c.content_md or "").strip() for c in chapters):
            raise AuditStateError("写标项目尚无章节正文，请先完成撰写")

        outline = OutlineRepository(self._db).list_flat(writing_project_id)
        by_outline = {c.outline_node_id: c for c in chapters}
        parts: list[str] = []
        for node in outline:
            chapter = by_outline.get(node.id)
            body = (chapter.content_md if chapter else "") or ""
            level = max(1, min(int(node.level or 1), 6))
            parts.append(f"{'#' * level} {node.title}\n\n{body}".rstrip() + "\n")
        bid_md = "\n".join(parts).strip() + "\n"

        audit_id = str(uuid4())
        title = (writing.title or "未命名标书").strip()[:200] or "未命名标书"
        bid_rel = f"audit/{user.id}/{audit_id}/bid_from_writing.md"
        atomic_publish_text(self._files_root, bid_rel, bid_md)

        row = AuditProject(
            id=audit_id,
            user_id=user.id,
            name=f"「{title}」质检"[:255],
            status=AuditProjectStatus.PARSING.value,
            step=1,
            source_project_id=writing_project_id,
            tender_name=title[:512],
            # 招文不复制，直接引用写标 ParseResult.markdown_path
            tender_text_path=md_rel,
            bid_path=bid_rel,
            bid_name="bid_from_writing.md",
            bid_text_path=bid_rel,
            check_types_json=json.dumps(["content"], ensure_ascii=False),
        )
        self._repo.add_project(row)

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.AUDIT_EXTRACT_FRAMEWORK.value,
                project_id=None,
                user_id=user.id,
                payload={"project_id": audit_id},
            )
        )
        row.extract_job_id = job.id
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def get_project(self, user: User, project_id: str) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=False)
        return self._to_public(row)

    def delete_project(self, user: User, project_id: str) -> None:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        # 来自写标深链时 tender_text_path 是引用路径，不可随质检项目删除
        skip_unlink = {row.tender_text_path} if row.source_project_id and row.tender_text_path else set()
        # bid_path 与 bid_text_path 可能指向同一组装 MD，去重后删除
        candidates = {
            row.tender_path,
            row.bid_path,
            row.tender_text_path,
            row.bid_text_path,
            row.report_docx_path,
        }
        for rel_path in candidates:
            if not rel_path or rel_path in skip_unlink:
                continue
            abs_path = self._files_root / rel_path
            if abs_path.is_file():
                abs_path.unlink(missing_ok=True)
        self._repo.delete_project(row)
        self._db.commit()

    def confirm_framework(
        self,
        user: User,
        project_id: str,
        payload: AuditFrameworkConfirmRequest | None = None,
    ) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if row.status != AuditProjectStatus.READY_CHECK.value:
            raise AuditStateError("读标未完成，暂不可确认框架")
        if not row.framework_json:
            raise AuditStateError("检查框架尚未生成")

        body = payload.framework if payload and payload.framework else None
        if body is not None:
            row.framework_json = json.dumps(body, ensure_ascii=False)
            row.framework_source = "manual"

        row.framework_confirmed_at = datetime.now(timezone.utc)
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def update_framework(
        self,
        user: User,
        project_id: str,
        payload: AuditFrameworkUpdateRequest,
    ) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if row.status != AuditProjectStatus.READY_CHECK.value:
            raise AuditStateError("当前状态不可编辑检查框架")
        if not row.framework_json:
            raise AuditStateError("检查框架尚未生成")
        row.framework_json = json.dumps(payload.framework, ensure_ascii=False)
        row.framework_source = "manual"
        row.framework_confirmed_at = None
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def run_check(self, user: User, project_id: str) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if not row.bid_path:
            raise AuditStateError("请先上传投标文件")
        if row.framework_confirmed_at is None:
            raise AuditStateError("请先确认检查框架")
        if row.status not in (
            AuditProjectStatus.READY_CHECK.value,
            AuditProjectStatus.DONE.value,
        ):
            raise AuditStateError("当前状态不可执行质检")

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.AUDIT_CONTENT_QC.value,
                project_id=None,
                user_id=user.id,
                payload={"project_id": project_id},
            )
        )
        row.check_job_id = job.id
        row.status = AuditProjectStatus.CHECKING.value
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def resolve_report_docx(self, user: User, project_id: str) -> tuple[Path, str]:
        row = assert_audit_project_access(self._db, user, project_id, write=False)
        if not row.report_docx_path:
            raise AuditStateError("报告尚未生成")
        path = self._files_root / row.report_docx_path
        if not path.is_file():
            raise AuditStateError("报告文件缺失，请重新执行质检")
        filename = f"{row.name or '质检报告'}.docx"
        safe = "".join(c if c.isalnum() or c in "._-()" else "_" for c in filename)
        return path, safe[:180] or "audit-report.docx"

    def list_findings(self, user: User, project_id: str) -> list[AuditFindingPublic]:
        assert_audit_project_access(self._db, user, project_id, write=False)
        return [self._finding_to_public(f) for f in self._repo.list_findings(project_id)]

    def update_finding(
        self,
        user: User,
        project_id: str,
        finding_id: str,
        payload: AuditFindingUpdateRequest,
    ) -> AuditFindingPublic:
        assert_audit_project_access(self._db, user, project_id, write=True)
        row = self._db.get(AuditFinding, finding_id)
        if row is None or row.project_id != project_id:
            raise AuditStateError("发现项不存在")
        allowed = {s.value for s in AuditFindingStatus}
        if payload.status not in allowed:
            raise AuditStateError("无效状态")
        row.status = payload.status
        if payload.review_note is not None:
            note = payload.review_note.strip()
            row.review_note = note or None
        row.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        row.reviewed_by = user.id
        self._db.commit()
        self._db.refresh(row)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="audit.finding_update",
            summary=f"更新发现项状态为 {payload.status}",
            resource_type="audit_finding",
            resource_id=finding_id,
            project_id=project_id,
        )
        self._db.commit()
        return self._finding_to_public(row)

    def get_report(self, user: User, project_id: str) -> AuditReportPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=False)
        findings = [self._finding_to_public(f) for f in self._repo.list_findings(project_id)]
        summary = self.load_json_dict(row.report_summary_json) or {}
        by_severity = summary.get("by_severity")
        if not isinstance(by_severity, dict):
            by_severity = {"high": 0, "medium": 0, "low": 0}
            for f in findings:
                by_severity[f.severity] = by_severity.get(f.severity, 0) + 1
        return AuditReportPublic(
            project_id=project_id,
            source_project_id=row.source_project_id,
            risk_count=row.risk_count,
            summary=summary,
            findings=findings,
            by_severity=by_severity,
        )

    def _to_public(self, row: AuditProject) -> AuditProjectPublic:
        owner = self._users.get_by_id(row.user_id)
        nickname = owner.nickname if owner else None
        report_ready = bool(
            row.report_docx_path and (self._files_root / row.report_docx_path).is_file()
        )
        return AuditProjectPublic(
            id=row.id,
            name=row.name,
            status=row.status,
            step=row.step,
            source_project_id=row.source_project_id,
            tender_name=row.tender_name,
            bid_name=row.bid_name,
            check_types=self.parse_check_types(row.check_types_json) or None,
            risk_count=row.risk_count,
            framework=self.load_json_dict(row.framework_json),
            framework_confirmed_at=row.framework_confirmed_at,
            framework_source=row.framework_source,
            extract_job_id=row.extract_job_id,
            check_job_id=row.check_job_id,
            report_ready=report_ready,
            report_summary=self.load_json_dict(row.report_summary_json),
            owner_nickname=nickname,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _finding_to_public(row: AuditFinding) -> AuditFindingPublic:
        return AuditFindingPublic(
            id=row.id,
            project_id=row.project_id,
            severity=row.severity,
            category=row.category,
            title=row.title,
            detail=row.detail,
            suggestion=row.suggestion,
            chapter_title=row.chapter_title,
            status=row.status,
            review_note=getattr(row, "review_note", None),
            reviewed_at=getattr(row, "reviewed_at", None),
            reviewed_by=getattr(row, "reviewed_by", None),
            created_at=row.created_at,
        )

    @staticmethod
    def new_finding(
        project_id: str,
        severity: str,
        category: str,
        title: str,
        detail: str,
        suggestion: str,
        chapter_title: str | None = None,
    ) -> AuditFinding:
        return AuditFinding(
            id=str(uuid4()),
            project_id=project_id,
            severity=severity,
            category=category,
            title=title,
            detail=detail,
            suggestion=suggestion,
            chapter_title=(chapter_title[:512] if chapter_title else None),
            status=AuditFindingStatus.OPEN.value,
        )

    @staticmethod
    def parse_check_types(raw: str | None) -> list[str]:
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(data, list):
            return []
        return [str(x) for x in data if str(x) in ("content", "seal")]

    @staticmethod
    def load_json_dict(raw: str | None) -> dict | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def conclusion_text(by_severity: dict[str, int]) -> str:
        high = by_severity.get("high", 0)
        if high > 0:
            return f"发现 {high} 项高风险，建议优先整改废标类问题后再递交。"
        total = sum(by_severity.values())
        if total == 0:
            return "未发现规则命中项，建议人工复核。"
        return f"共 {total} 项待处理风险，请按报告逐项整改。"
