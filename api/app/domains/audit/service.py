"""标书审核用例：MVP 同步启发式读标与质检。"""

from __future__ import annotations

import json
import shutil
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
    AuditProjectCreateRequest,
    AuditProjectPublic,
    AuditReportPublic,
)
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.auth.repository import UserRepository

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_EXT = {".doc", ".docx", ".pdf", ".txt", ".md", ".markdown"}

# 投标稿文本扫描：缺失即记为风险项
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

    def get_project(self, user: User, project_id: str) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=False)
        return self._to_public(row)

    def delete_project(self, user: User, project_id: str) -> None:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        for rel_path in (row.tender_path, row.bid_path):
            if rel_path:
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
        ):
            raise AuditStateError("已上传招文后请删除项目重建，或等待当前流程结束")

        rel_path = self._save_file(row.user_id, project_id, "tender", filename, content)
        row.tender_path = rel_path
        row.tender_name = Path(filename).name[:512]
        row.status = AuditProjectStatus.PARSING.value
        row.step = 1
        self._db.commit()

        # MVP：同步启发式「读标」，不挂 MinerU Job
        framework = self._build_heuristic_framework(row.tender_name or filename)
        row.framework_json = json.dumps(framework, ensure_ascii=False)
        row.status = AuditProjectStatus.READY_CHECK.value
        row.step = 2
        if not row.name or row.name == "未命名质检项目":
            stem = Path(filename).stem
            if stem:
                row.name = stem[:255]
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
        if not check_types:
            raise AuditUploadError("请至少选择一种质检类型")

        rel_path = self._save_file(row.user_id, project_id, "bid", filename, content)
        row.bid_path = rel_path
        row.bid_name = Path(filename).name[:512]
        row.check_types_json = json.dumps(check_types, ensure_ascii=False)
        row.status = AuditProjectStatus.CHECKING.value
        row.step = 3
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def run_check(self, user: User, project_id: str) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if not row.bid_path:
            raise AuditStateError("请先上传投标文件")
        if row.status not in (
            AuditProjectStatus.CHECKING.value,
            AuditProjectStatus.READY_CHECK.value,
            AuditProjectStatus.DONE.value,
        ):
            raise AuditStateError("当前状态不可执行质检")

        check_types = self._parse_check_types(row.check_types_json)
        findings = self._scan_bid(row, check_types)
        self._repo.replace_findings(project_id, findings)

        by_severity = {"high": 0, "medium": 0, "low": 0}
        for f in findings:
            by_severity[f.severity] = by_severity.get(f.severity, 0) + 1

        summary = {
            "conclusion": self._conclusion_text(by_severity),
            "by_severity": by_severity,
            "check_types": check_types,
        }
        row.report_summary_json = json.dumps(summary, ensure_ascii=False)
        row.risk_count = len(findings)
        row.status = AuditProjectStatus.DONE.value
        row.step = 3
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def list_findings(self, user: User, project_id: str) -> list[AuditFindingPublic]:
        assert_audit_project_access(self._db, user, project_id, write=False)
        return [self._finding_to_public(f) for f in self._repo.list_findings(project_id)]

    def get_report(self, user: User, project_id: str) -> AuditReportPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=False)
        findings = [self._finding_to_public(f) for f in self._repo.list_findings(project_id)]
        summary = self._load_json(row.report_summary_json) or {}
        by_severity = summary.get("by_severity")
        if not isinstance(by_severity, dict):
            by_severity = {"high": 0, "medium": 0, "low": 0}
            for f in findings:
                by_severity[f.severity] = by_severity.get(f.severity, 0) + 1
        return AuditReportPublic(
            project_id=project_id,
            risk_count=row.risk_count,
            summary=summary,
            findings=findings,
            by_severity=by_severity,
        )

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
            raise AuditUploadError("不支持的文件类型")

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
        ext = bid_path.suffix.lower() if bid_path.is_file() else ""

        if "content" in check_types:
            if ext in {".txt", ".md", ".markdown"} and bid_path.is_file():
                try:
                    text = bid_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    text = ""
                lowered = text.lower()
                for keyword, category, severity, title, suggestion in _CONTENT_RULES:
                    if keyword.lower() not in lowered and keyword not in text:
                        findings.append(
                            self._new_finding(
                                row.id,
                                severity,
                                category,
                                title,
                                f"投标稿正文中未检索到「{keyword}」相关表述。",
                                suggestion,
                            )
                        )
                if len(text.strip()) < 200:
                    findings.append(
                        self._new_finding(
                            row.id,
                            AuditFindingSeverity.MEDIUM.value,
                            "format",
                            "投标稿篇幅过短",
                            "当前文本长度明显偏短，可能缺少完整章节。",
                            "对照招标文件目录补齐各章正文后再复检。",
                        )
                    )
            else:
                # PDF/DOCX 等：MVP 占位风险项
                findings.append(
                    self._new_finding(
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
                self._new_finding(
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
                self._new_finding(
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
    def _build_heuristic_framework(tender_name: str) -> dict:
        name_lower = (tender_name or "").lower()
        extra_reject = 2 if "废标" in tender_name or "否决" in tender_name else 0
        return {
            "source": "heuristic_mvp",
            "tender_hint": tender_name,
            "groups": [
                {
                    "key": "reject",
                    "title": "废标风险条款",
                    "count": 12 + extra_reject,
                    "items": [
                        "投标保证金与有效期",
                        "联合体与分包限制",
                        "签字盖章形式要求",
                    ],
                },
                {
                    "key": "response",
                    "title": "资格与响应完整性",
                    "count": 8,
                    "items": [
                        "资质证书与业绩证明",
                        "技术参数逐条响应",
                        "商务条款偏离表",
                    ],
                },
                {
                    "key": "blind",
                    "title": "暗标与格式规范",
                    "count": 5 if "暗标" not in name_lower else 7,
                    "items": [
                        "版式与字体统一",
                        "隐去投标人识别信息",
                        "页码与目录规范",
                    ],
                },
            ],
        }

    def _to_public(self, row: AuditProject) -> AuditProjectPublic:
        owner = self._users.get_by_id(row.user_id)
        nickname = owner.nickname if owner else None
        return AuditProjectPublic(
            id=row.id,
            name=row.name,
            status=row.status,
            step=row.step,
            tender_name=row.tender_name,
            bid_name=row.bid_name,
            check_types=self._parse_check_types(row.check_types_json) or None,
            risk_count=row.risk_count,
            framework=self._load_json(row.framework_json),
            report_summary=self._load_json(row.report_summary_json),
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
            status=row.status,
            created_at=row.created_at,
        )

    @staticmethod
    def _new_finding(
        project_id: str,
        severity: str,
        category: str,
        title: str,
        detail: str,
        suggestion: str,
    ) -> AuditFinding:
        return AuditFinding(
            id=str(uuid4()),
            project_id=project_id,
            severity=severity,
            category=category,
            title=title,
            detail=detail,
            suggestion=suggestion,
            status=AuditFindingStatus.OPEN.value,
        )

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"

    @staticmethod
    def _parse_check_types(raw: str | None) -> list[str]:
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
    def _load_json(raw: str | None) -> dict | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _conclusion_text(by_severity: dict[str, int]) -> str:
        high = by_severity.get("high", 0)
        if high > 0:
            return f"发现 {high} 项高风险，建议优先整改废标类问题后再递交。"
        total = sum(by_severity.values())
        if total == 0:
            return "未发现规则命中项，建议人工复核。"
        return f"共 {total} 项待处理风险，请按报告逐项整改。"
