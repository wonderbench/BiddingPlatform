"""标书审核用例：LLM 框架提取 + 确认门禁 + 异步质检。"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.audit.access import assert_audit_project_access
from app.domains.audit.enums import (
    AuditFindingSeverity,
    AuditFindingStatus,
    AuditProjectStatus,
)
from app.domains.audit.errors import AuditStateError, AuditUploadError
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
from app.domains.audit.text_extract import extract_plain_text, write_extracted_text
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

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
# 仅接受可真实抽取全文的格式（.doc/.pdf 当前仅占位，拒绝上传）
ALLOWED_EXT = {".docx", ".txt", ".md", ".markdown"}

_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)

_CONTENT_RULES: list[tuple[str, str, str, str, str]] = [
    (
        "投标保证金",
        "reject",
        AuditFindingSeverity.HIGH.value,
        "未明确投标保证金",
        "对照招标文件核对保证金金额、形式与到账要求，并在投标函中明确承诺。",
    ),
    (
        "法定代表人",
        "reject",
        AuditFindingSeverity.HIGH.value,
        "法定代表人信息表述不足",
        "补充法定代表人姓名、职务及身份证明，并与授权委托链条一致。",
    ),
    (
        "营业执照",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "资格证明材料不完整",
        "附有效营业执照复印件并加盖公章，确保在有效期内。",
    ),
    (
        "授权委托",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "授权委托材料可能缺失",
        "如由代理人签署，应附法定代表人授权委托书及双方身份证明。",
    ),
    (
        "投标有效期",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "投标有效期未明确",
        "在投标函中写明投标有效期，且不低于招标文件要求。",
    ),
    (
        "技术响应",
        "response",
        AuditFindingSeverity.MEDIUM.value,
        "技术响应章节薄弱",
        "按招标技术要求逐条响应，避免笼统承诺。",
    ),
    (
        "暗标",
        "blind",
        AuditFindingSeverity.LOW.value,
        "暗标格式提示",
        "检查是否存在可识别投标人身份的页眉页脚、特殊字体或彩色标识。",
    ),
]


class AuditService:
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
        bid_abs = self._files_root / bid_rel
        bid_abs.parent.mkdir(parents=True, exist_ok=True)
        bid_abs.write_text(bid_md, encoding="utf-8")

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

    def upload_tender(
        self,
        user: User,
        project_id: str,
        filename: str,
        content: bytes,
    ) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if row.status not in (
            AuditProjectStatus.DRAFT.value,
            AuditProjectStatus.READY_CHECK.value,
            AuditProjectStatus.FAILED.value,
            AuditProjectStatus.PARSING.value,
        ):
            raise AuditStateError("已上传招文后请删除项目重建，或等待当前流程结束")

        rel_path = self._save_file(row.user_id, project_id, "tender", filename, content)
        row.tender_path = rel_path
        row.tender_name = Path(filename).name[:512]
        row.framework_json = None
        row.framework_confirmed_at = None
        row.framework_source = None
        row.status = AuditProjectStatus.PARSING.value
        row.step = 1

        abs_file = self._files_root / rel_path
        plain = extract_plain_text(abs_file, row.tender_name or filename)
        text_rel = f"audit/{row.user_id}/{project_id}/tender_text_{uuid4().hex[:8]}.txt"
        row.tender_text_path = write_extracted_text(self._files_root, text_rel, plain)

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.AUDIT_EXTRACT_FRAMEWORK.value,
                project_id=None,
                user_id=user.id,
                payload={"project_id": project_id},
            )
        )
        row.extract_job_id = job.id

        if not row.name or row.name == "未命名质检项目":
            stem = Path(filename).stem
            if stem:
                row.name = stem[:255]

        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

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

    def upload_bid(
        self,
        user: User,
        project_id: str,
        filename: str,
        content: bytes,
        check_types: list[str],
    ) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if row.status != AuditProjectStatus.READY_CHECK.value:
            raise AuditStateError("请先完成招标文件读标，且处于待质检状态")
        if row.framework_confirmed_at is None:
            raise AuditStateError("请先确认检查框架后再上传投标文件")
        if not check_types:
            raise AuditUploadError("请至少选择一种质检类型")

        rel_path = self._save_file(row.user_id, project_id, "bid", filename, content)
        row.bid_path = rel_path
        row.bid_name = Path(filename).name[:512]
        row.check_types_json = json.dumps(check_types, ensure_ascii=False)

        abs_file = self._files_root / rel_path
        plain = extract_plain_text(abs_file, row.bid_name or filename)
        text_rel = f"audit/{row.user_id}/{project_id}/bid_text_{uuid4().hex[:8]}.txt"
        row.bid_text_path = write_extracted_text(self._files_root, text_rel, plain)

        row.status = AuditProjectStatus.READY_CHECK.value
        row.step = 3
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

    def scan_bid_heuristic(self, row: AuditProject, check_types: list[str]) -> list[AuditFinding]:
        return self._scan_bid(row, check_types)

    def _save_file(
        self,
        user_id: str,
        project_id: str,
        kind: str,
        filename: str,
        content: bytes,
    ) -> str:
        if not content:
            raise AuditUploadError("文件内容为空")
        if len(content) > MAX_UPLOAD_BYTES:
            raise AuditUploadError("单文件最大 50MB")
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise AuditUploadError("不支持的文件类型，请上传 .docx / .txt / .md")

        safe = self._safe_filename(filename)
        rel = f"audit/{user_id}/{project_id}/{kind}_{safe}"
        formal = self._files_root / rel
        tmp_dir = self._files_root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        formal.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{uuid4()}{ext}"
        try:
            tmp_path.write_bytes(content)
            shutil.move(str(tmp_path), str(formal))
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise AuditUploadError(f"文件写入失败: {exc}") from exc
        return rel

    def _scan_bid(self, row: AuditProject, check_types: list[str]) -> list[AuditFinding]:
        findings: list[AuditFinding] = []
        bid_path = self._files_root / (row.bid_path or "")
        text = ""
        if row.bid_text_path:
            text_path = self._files_root / row.bid_text_path
            if text_path.is_file():
                try:
                    text = text_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    text = ""

        if "content" in check_types:
            if text.strip():
                lowered = text.lower()
                for keyword, category, severity, title, suggestion in _CONTENT_RULES:
                    pos = text.find(keyword)
                    if pos < 0:
                        pos = lowered.find(keyword.lower())
                    if pos < 0:
                        findings.append(
                            self.new_finding(
                                row.id,
                                severity,
                                category,
                                title,
                                f"投标稿正文中未检索到「{keyword}」相关表述。",
                                suggestion,
                                chapter_title=None,
                            )
                        )
                    else:
                        # 命中落在 ATX 节内时解析章节名（缺失类不落 finding）
                        _ = self._nearest_atx_heading_title(text, pos)
                if len(text.strip()) < 200:
                    findings.append(
                        self.new_finding(
                            row.id,
                            AuditFindingSeverity.MEDIUM.value,
                            "format",
                            "投标稿篇幅过短",
                            "当前文本长度明显偏短，可能缺少完整章节。",
                            "对照招标文件目录补齐各章正文后再复检。",
                        )
                    )
            else:
                findings.append(
                    self.new_finding(
                        row.id,
                        AuditFindingSeverity.MEDIUM.value,
                        "format",
                        "非纯文本格式，已启用规则占位扫描",
                        f"文件「{row.bid_name}」需后续接入解析流水线后做深度对照。",
                        "可先导出为 Markdown/文本复检，或等待 Phase C 全文解析能力。",
                    )
                )

        if "seal" in check_types:
            findings.append(
                self.new_finding(
                    row.id,
                    AuditFindingSeverity.LOW.value,
                    "seal",
                    "签章齐全性待人工复核",
                    "签章质检通道尚未接入多模态识别，本项为占位提示。",
                    "逐页核对投标函、授权书、报价表等关键页公章与法人章。",
                )
            )

        if not findings:
            findings.append(
                self.new_finding(
                    row.id,
                    AuditFindingSeverity.LOW.value,
                    "response",
                    "未发现明显规则命中",
                    "启发式规则未命中高风险关键词，仍建议人工通读。",
                    "重点复核废标条款与评分响应表。",
                )
            )
        return findings

    @staticmethod
    def _nearest_atx_heading_title(text: str, offset: int) -> str | None:
        """返回 offset 之前最近的 ATX 标题文案；无标题则 None。"""
        best: str | None = None
        for match in _ATX_HEADING_RE.finditer(text):
            if match.start() > offset:
                break
            title = match.group(2).strip()
            if title:
                best = title[:512]
        return best

    @staticmethod
    def build_heuristic_framework(tender_name: str) -> dict:
        name_lower = (tender_name or "").lower()
        extra_reject = 2 if "废标" in tender_name or "否决" in tender_name else 0
        reject_items = [
            {"title": "投标保证金与有效期", "severity_hint": "high", "rule_text": "核对保证金与有效期"},
            {"title": "联合体与分包限制", "severity_hint": "high", "rule_text": "核对联合体与分包条款"},
            {"title": "签字盖章形式要求", "severity_hint": "medium", "rule_text": "核对签章要求"},
        ]
        response_items = [
            {"title": "资质证书与业绩证明", "severity_hint": "medium", "rule_text": "资格证明材料"},
            {"title": "技术参数逐条响应", "severity_hint": "medium", "rule_text": "技术响应完整性"},
            {"title": "商务条款偏离表", "severity_hint": "medium", "rule_text": "商务偏离"},
        ]
        blind_items = [
            {"title": "版式与字体统一", "severity_hint": "low", "rule_text": "暗标版式"},
            {"title": "隐去投标人识别信息", "severity_hint": "low", "rule_text": "暗标匿名"},
            {"title": "页码与目录规范", "severity_hint": "low", "rule_text": "格式规范"},
        ]
        return {
            "source": "heuristic",
            "tender_hint": tender_name,
            "groups": [
                {
                    "key": "reject",
                    "title": "废标风险条款",
                    "count": len(reject_items) + extra_reject,
                    "items": reject_items,
                },
                {
                    "key": "response",
                    "title": "资格与响应完整性",
                    "count": len(response_items),
                    "items": response_items,
                },
                {
                    "key": "blind",
                    "title": "暗标与格式规范",
                    "count": len(blind_items) + (2 if "暗标" in name_lower else 0),
                    "items": blind_items,
                },
            ],
        }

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
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"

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
